use serde_json::{json, Map, Value};
use std::io::Read;

const ENV_VAR: &str = "MBOT_CONFIG";
const ENV_ALIAS: &str = "RBOT_CONFIG";
const CONFIG_NAME: &str = "M_bot_config.conf";
const BLOCKS: [&str; 5] = ["oci", "bark", "azure", "ssh", "solusvm"];
const RESERVED: [&str; 3] = ["azure", "ssh", "solusvm"];
const INI_ORDER: [&str; 5] = ["user", "fingerprint", "tenancy", "region", "key_file"];
const ALLOWED: [&str; 7] = ["user", "fingerprint", "tenancy", "region", "key_file", "pass_phrase", "security_token_file"];

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => {
            if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 && f.abs() < 9e15 {
                    return format!("{}", f as i64);
                }
            }
            n.to_string()
        }
        Value::String(s) => s.clone(),
        _ => serde_json::to_string(v).unwrap_or_default(),
    }
}
fn dct(v: &Value) -> Map<String, Value> {
    match v { Value::Object(o) => o.clone(), _ => Map::new() }
}
fn lst(v: &Value) -> Vec<Value> {
    match v { Value::Array(a) => a.clone(), _ => vec![] }
}
fn get<'a>(inp: &'a Map<String, Value>, keys: &[&str]) -> Value {
    for k in keys {
        if let Some(v) = inp.get(*k) { return v.clone(); }
    }
    Value::Null
}
fn has(inp: &Map<String, Value>, k: &str) -> bool { inp.contains_key(k) }
fn estage(inp: &Map<String, Value>) -> String { ss(&get(inp, &["error_stage"])) }
fn expand_home(path: &str, home: &str) -> String {
    let p = path.trim();
    let h = home.trim().trim_end_matches('/');
    if p == "~" { return if h.is_empty() { p.into() } else { h.into() }; }
    if let Some(rest) = p.strip_prefix("~/") {
        if !h.is_empty() { return format!("{}/{}", h, rest); }
    }
    p.into()
}
fn join_path(base: &str, name: &str) -> String {
    let b = base.trim().trim_end_matches('/');
    if b.is_empty() { name.into() } else { format!("{}/{}", b, name) }
}
fn parent_of(path: &str) -> String {
    let p = path.trim_end_matches('/');
    match p.rfind('/') {
        None => ".".into(),
        Some(0) => "/".into(),
        Some(i) => p[..i].into(),
    }
}
fn exists_of(inp: &Map<String, Value>, path: &str) -> bool {
    let ex = get(inp, &["exists", "existing"]);
    match &ex {
        Value::Object(o) => o.get(path).map(truthy).unwrap_or(false),
        Value::Array(a) => a.iter().any(|x| ss(x) == path),
        _ => truthy(&ex),
    }
}
fn split_lines(s: &str) -> Vec<String> {
    let mut out: Vec<String> = s.split('\n').map(|x| x.trim_end_matches('\r').to_string()).collect();
    if s.ends_with('\n') { out.pop(); }
    if s.is_empty() { return vec![]; }
    out
}
fn lines_of(inp: &Map<String, Value>, keys: &[&str]) -> Vec<String> {
    let v = get(inp, keys);
    match &v {
        Value::String(s) => split_lines(s),
        Value::Array(a) => a.iter().map(ss).collect(),
        _ => vec![],
    }
}
fn sorted_keys(o: &Map<String, Value>) -> Vec<String> {
    let mut k: Vec<String> = o.keys().cloned().collect();
    k.sort();
    k
}
fn empty_cfg() -> Value {
    json!({"oci":{"profiles":{}},"cloudflare":{},"bark":{},
           "azure":{"profiles":{}},"ssh":{"values":{}},
           "solusvm":{"profiles":{},"values":{}}})
}
fn norm_cfg(v: &Value) -> Map<String, Value> {
    let mut cfg = dct(&empty_cfg());
    let src = dct(v);
    for k in ["oci", "cloudflare", "bark", "azure", "ssh", "solusvm"] {
        if let Some(Value::Object(_)) = src.get(k) {
            cfg.insert(k.into(), src[k].clone());
        }
    }
    let ensure = |cfg: &mut Map<String, Value>, block: &str, sub: &str| {
        let mut b = dct(cfg.get(block).unwrap_or(&Value::Null));
        if !matches!(b.get(sub), Some(Value::Object(_))) {
            b.insert(sub.into(), json!({}));
        }
        cfg.insert(block.into(), Value::Object(b));
    };
    ensure(&mut cfg, "oci", "profiles");
    ensure(&mut cfg, "azure", "profiles");
    ensure(&mut cfg, "ssh", "values");
    ensure(&mut cfg, "solusvm", "profiles");
    ensure(&mut cfg, "solusvm", "values");
    cfg
}
fn clean(v: &Value) -> String {
    ss(v).replace('\r', "").replace('\n', "").trim().to_string()
}
fn require_err(v: &Value) -> String {
    let s = ss(v);
    if s.contains('\r') || s.contains('\n') {
        "配置值不能包含换行 / value must not contain newlines".into()
    } else { String::new() }
}
fn parse_bool(v: &Value) -> bool {
    match v {
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        _ => ["true", "1", "yes", "on"].contains(&ss(v).trim().to_lowercase().as_str()),
    }
}
fn parse_chat(v: &Value) -> Value {
    match v {
        Value::Bool(_) => json!(ss(v)),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { return json!(i); }
            if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 { return json!(f as i64); }
            }
            json!(ss(v).trim())
        }
        _ => {
            let s = ss(v).trim().to_string();
            let t = s.strip_prefix(['+', '-']).unwrap_or(&s);
            if !t.is_empty() && t.chars().all(|c| c.is_ascii_digit()) {
                if let Ok(i) = s.parse::<i64>() { return json!(i); }
            }
            json!(s)
        }
    }
}
fn parse_block_lines(lines: &[String]) -> (Map<String, Value>, Map<String, Value>) {
    let mut profiles = Map::new();
    let mut values = Map::new();
    let mut current: Option<String> = None;
    for raw in lines {
        let s = raw.trim();
        if s.is_empty() || s.starts_with('#') || s.starts_with(';') { continue; }
        if s.starts_with('[') && s.ends_with(']') && s.len() > 2 {
            let name = s[1..s.len() - 1].trim().to_string();
            if !name.is_empty() && !profiles.contains_key(&name) {
                profiles.insert(name.clone(), json!({}));
            }
            current = Some(name);
            continue;
        }
        if let Some(i) = s.find('=') {
            let k = s[..i].trim().to_string();
            if k.is_empty() { continue; }
            let val = s[i + 1..].trim().to_string();
            if let Some(c) = &current {
                let mut p = dct(profiles.get(c).unwrap_or(&Value::Null));
                p.insert(k, json!(val));
                profiles.insert(c.clone(), Value::Object(p));
            } else {
                values.insert(k, json!(val));
            }
        }
    }
    (profiles, values)
}
fn parse_ini_lines(lines: &[String]) -> (Map<String, Value>, String) {
    let mut profiles = Map::new();
    let mut current: Option<String> = None;
    for raw in lines {
        let s = raw.trim();
        if s.is_empty() || s.starts_with('#') || s.starts_with(';') { continue; }
        if s.starts_with('[') {
            if !s.ends_with(']') || s.len() <= 2 {
                return (Map::new(), "MissingSectionHeaderError".into());
            }
            let mut name = s[1..s.len() - 1].trim().to_string();
            if name.to_lowercase() == "default" { name = "DEFAULT".into(); }
            if !profiles.contains_key(&name) {
                profiles.insert(name.clone(), json!({}));
            }
            current = Some(name);
            continue;
        }
        let c = match &current {
            None => return (Map::new(), "MissingSectionHeaderError".into()),
            Some(c) => c.clone(),
        };
        let sep = if s.contains('=') { '=' } else if s.contains(':') { ':' } else {
            return (Map::new(), "ParsingError".into());
        };
        let i = s.find(sep).unwrap();
        let k = s[..i].trim().to_lowercase();
        if !k.is_empty() {
            let mut p = dct(profiles.get(&c).unwrap_or(&Value::Null));
            p.insert(k, json!(s[i + 1..].trim()));
            profiles.insert(c, Value::Object(p));
        }
    }
    (profiles, String::new())
}
fn block_marker(s: &str) -> (Option<String>, Option<String>) {
    let t = s.trim().to_lowercase();
    let t = t.trim_start_matches('#').trim().to_string();
    for b in BLOCKS.iter().chain(["cloudflare"].iter()) {
        if t == format!("{}=begin", b) || t == format!("{} begin", b) || t == format!("begin {}", b) {
            return (Some(b.to_string()), Some("begin".into()));
        }
        if t == format!("{}=end", b) || t == format!("{} end", b) || t == format!("end {}", b) {
            return (Some(b.to_string()), Some("end".into()));
        }
    }
    (None, None)
}
fn cf_key(k: &str) -> &str {
    match k { "cf_email" => "email", "cf_key" => "key", _ => k }
}
fn load_cfg(lines: &[String]) -> Map<String, Value> {
    let mut cfg = dct(&empty_cfg());
    let mut block: Option<String> = None;
    let mut buf: Vec<String> = vec![];
    let mut top: Vec<(String, String)> = vec![];
    fn flush(cfg: &mut Map<String, Value>, block: &Option<String>, buf: &[String]) {
        let b = match block { None => return, Some(b) => b.as_str() };
        let (profiles, values) = parse_block_lines(buf);
        match b {
            "oci" => {
                let mut oci = dct(cfg.get("oci").unwrap_or(&Value::Null));
                oci.insert("profiles".into(), Value::Object(profiles));
                cfg.insert("oci".into(), Value::Object(oci));
                let mut cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
                for (k, v) in &values {
                    if (k == "cf_email" || k == "cf_key") && truthy(v) {
                        cf.insert(cf_key(k).into(), v.clone());
                    }
                }
                cfg.insert("cloudflare".into(), Value::Object(cf));
            }
            "bark" => {
                let mut bark = Map::new();
                for (k, v) in &values {
                    if k == "enabled" { bark.insert(k.clone(), json!(parse_bool(v))); }
                    else if k == "chat" { bark.insert(k.clone(), parse_chat(v)); }
                    else if truthy(v) { bark.insert(k.clone(), v.clone()); }
                }
                cfg.insert("bark".into(), Value::Object(bark));
            }
            "cloudflare" => {
                let mut cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
                for (k, v) in &values {
                    if truthy(v) { cf.insert(cf_key(k).into(), v.clone()); }
                }
                cfg.insert("cloudflare".into(), Value::Object(cf));
            }
            "azure" => {
                let mut d = dct(cfg.get("azure").unwrap_or(&Value::Null));
                d.insert("profiles".into(), Value::Object(profiles));
                if !values.is_empty() { d.insert("values".into(), Value::Object(values)); }
                cfg.insert("azure".into(), Value::Object(d));
            }
            "ssh" => {
                let mut d = dct(cfg.get("ssh").unwrap_or(&Value::Null));
                d.insert("values".into(), Value::Object(values));
                if !profiles.is_empty() { d.insert("profiles".into(), Value::Object(profiles)); }
                cfg.insert("ssh".into(), Value::Object(d));
            }
            "solusvm" => {
                let mut d = dct(cfg.get("solusvm").unwrap_or(&Value::Null));
                d.insert("profiles".into(), Value::Object(profiles));
                d.insert("values".into(), Value::Object(values));
                cfg.insert("solusvm".into(), Value::Object(d));
            }
            _ => {}
        }
    }
    for raw in lines {
        let (b, kind) = block_marker(raw);
        if kind.as_deref() == Some("begin") {
            flush(&mut cfg, &block, &buf);
            block = b; buf = vec![];
            continue;
        }
        if kind.as_deref() == Some("end") {
            flush(&mut cfg, &block, &buf);
            block = None; buf = vec![];
            continue;
        }
        if block.is_some() { buf.push(raw.clone()); continue; }
        let t = raw.trim();
        if t.is_empty() || t.starts_with('#') || t.starts_with(';') || !t.contains('=') { continue; }
        let i = t.find('=').unwrap();
        top.push((t[..i].trim().into(), t[i + 1..].trim().into()));
    }
    flush(&mut cfg, &block, &buf);
    for (k, v) in top {
        if (k == "cf_email" || k == "cf_key") && !v.is_empty() {
            let mut cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
            cf.entry(cf_key(&k).to_string()).or_insert(json!(v));
            cfg.insert("cloudflare".into(), Value::Object(cf));
        } else if let Some(key) = k.strip_prefix("bark_") {
            let mut bark = dct(cfg.get("bark").unwrap_or(&Value::Null));
            if key == "enabled" { bark.insert(key.into(), json!(parse_bool(&json!(v)))); }
            else if key == "chat" { bark.insert(key.into(), parse_chat(&json!(v))); }
            else if !v.is_empty() { bark.entry(key.to_string()).or_insert(json!(v)); }
            cfg.insert("bark".into(), Value::Object(bark));
        }
    }
    cfg
}
fn profile_lines_list(profiles: &Map<String, Value>, order: &[String], allowed: &[String]) -> (Vec<String>, String) {
    let mut lines = vec![];
    for name in sorted_keys(profiles) {
        let fields = dct(profiles.get(&name).unwrap_or(&Value::Null));
        for k in sorted_keys(&fields) {
            if k.starts_with('_') { continue; }
            if !allowed.contains(&k) && !clean(fields.get(&k).unwrap_or(&Value::Null)).is_empty() {
                return (vec![], format!("未知配置键 / unknown key: {}", k));
            }
        }
        lines.push(format!("[{}]", name));
        let mut done: Vec<String> = vec![];
        for k in order {
            if let Some(v) = fields.get(k) {
                if !clean(v).is_empty() {
                    let e = require_err(v);
                    if !e.is_empty() { return (vec![], e); }
                    lines.push(format!("{}={}", k, clean(v)));
                    done.push(k.clone());
                }
            }
        }
        for k in sorted_keys(&fields) {
            if done.contains(&k) || k.starts_with('_') { continue; }
            let v = fields.get(&k).unwrap_or(&Value::Null);
            if clean(v).is_empty() { continue; }
            let e = require_err(v);
            if !e.is_empty() { return (vec![], e); }
            lines.push(format!("{}={}", k, clean(v)));
        }
        lines.push(String::new());
    }
    (lines, String::new())
}
fn flat_lines_list(values: &Value) -> Vec<String> {
    let o = dct(values);
    let mut lines = vec![];
    for k in sorted_keys(&o) {
        if k.starts_with('_') { continue; }
        lines.push(format!("{}={}", k, clean(o.get(&k).unwrap_or(&Value::Null))));
    }
    lines
}
fn bark_lines_list(bark_v: &Value) -> Vec<String> {
    let bark = dct(bark_v);
    let mut lines = vec!["# BEGIN bark".to_string(), String::new()];
    for k in ["url", "key"] {
        lines.push(format!("{}={}", k, clean(bark.get(k).unwrap_or(&Value::Null))));
    }
    lines.push(format!("enabled={}", if parse_bool(bark.get("enabled").unwrap_or(&Value::Null)) { "true" } else { "false" }));
    let chat = bark.get("chat").cloned().unwrap_or(Value::Null);
    lines.push(format!("chat={}", if chat.is_null() { String::new() } else { clean(&chat) }));
    for k in sorted_keys(&bark) {
        if ["url", "key", "enabled", "chat"].contains(&k.as_str()) || k.starts_with('_') { continue; }
        lines.push(format!("{}={}", k, clean(bark.get(&k).unwrap_or(&Value::Null))));
    }
    lines.push(String::new());
    lines.push("# END bark".into());
    lines
}
fn comments(key: &str) -> Vec<String> {
    let v: &[&str] = match key {
        "header" => &["# M.Bot 配置文件 / M.Bot configuration", "# 由面板或机器人维护，请勿手工删除区块标记。", "# Maintained by the panel/bot; keep the block markers."],
        "oci" => &["# ---- OCI 账号 / OCI profiles ----", "# 每个 [profile] 一组 user/fingerprint/tenancy/region/key_file。"],
        "cloudflare" => &["# ---- Cloudflare ----", "# cf_email 与 cf_key 配套使用；token 不写在此处。"],
        "bark" => &["# ---- Bark 通知 / Bark notifications ----"],
        "userinfo" => &["# ---- 用户信息 / user info ----"],
        "local" => &["# ---- 本机模型 / local model ----"],
        "azure" => &["# ---- Azure（预留）/ Azure (reserved) ----"],
        "ssh" => &["# ---- SSH（预留）/ SSH (reserved) ----"],
        "solusvm" => &["# ---- SolusVM（预留）/ SolusVM (reserved) ----"],
        "examples" => &["# 示例 / examples:", "# [DEFAULT]", "# user=ocid1.user.oc1..example", "# key_file=/root/.oci/example.pem"],
        _ => &[],
    };
    v.iter().map(|s| s.to_string()).collect()
}
fn save_text(cfg: &Map<String, Value>) -> (Vec<String>, String) {
    let mut lines = comments("header");
    lines.push(String::new());
    lines.extend(comments("oci"));
    lines.push("# BEGIN oci".into());
    let oci = dct(cfg.get("oci").unwrap_or(&Value::Null));
    let profiles = dct(oci.get("profiles").unwrap_or(&Value::Null));
    let order: Vec<String> = INI_ORDER.iter().map(|s| s.to_string()).collect();
    let allowed: Vec<String> = ALLOWED.iter().map(|s| s.to_string()).collect();
    let (pl, err) = profile_lines_list(&profiles, &order, &allowed);
    if !err.is_empty() { return (vec![], err); }
    lines.extend(pl);
    lines.push("# END oci".into());
    lines.push(String::new());
    lines.extend(comments("cloudflare"));
    let cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
    lines.push(format!("cf_email={}", clean(cf.get("email").unwrap_or(&Value::Null))));
    lines.push(format!("cf_key={}", clean(cf.get("key").unwrap_or(&Value::Null))));
    lines.push(String::new());
    lines.extend(comments("bark"));
    lines.extend(bark_lines_list(cfg.get("bark").unwrap_or(&Value::Null)));
    lines.push(String::new());
    lines.push("=".repeat(44));
    lines.extend(comments("userinfo"));
    lines.extend(comments("local"));
    lines.push(String::new());
    for block in RESERVED {
        let data = dct(cfg.get(block).unwrap_or(&Value::Null));
        let profs = dct(data.get("profiles").unwrap_or(&Value::Null));
        let vals = dct(data.get("values").unwrap_or(&Value::Null));
        let has = !profs.is_empty() || !vals.is_empty();
        if block == "solusvm" && !has { continue; }
        lines.extend(comments(block));
        lines.push(format!("# BEGIN {}", block));
        if !profs.is_empty() {
            let mut keys: Vec<String> = vec![];
            for p in profs.values() {
                for k in dct(p).keys() {
                    if !keys.contains(k) { keys.push(k.clone()); }
                }
            }
            let (pl, err) = profile_lines_list(&profs, &[], &keys);
            if !err.is_empty() { return (vec![], err); }
            lines.extend(pl);
        }
        lines.extend(flat_lines_list(&Value::Object(vals)));
        lines.push(format!("# END {}", block));
        lines.push(String::new());
    }
    lines.extend(comments("examples"));
    (lines, String::new())
}
fn atomic_calls(path: &str) -> Value {
    json!([{"call":"makedirs","path":parent_of(path),"mode":"0700"},
           {"call":"mkstemp","dir":parent_of(path)},
           {"call":"replace","path":path},
           {"call":"chmod","path":path,"mode":"0600"}])
}
fn home_of(inp: &Map<String, Value>) -> String {
    let h = ss(&get(inp, &["home"])).trim().to_string();
    if h.is_empty() { "~".into() } else { h }
}
fn root_of(inp: &Map<String, Value>) -> String {
    let r = ss(&get(inp, &["root", "install_root"])).trim().to_string();
    if r.is_empty() { "/root".into() } else { r }
}
fn resolve_config(inp: &Map<String, Value>) -> (String, String) {
    let env = dct(&get(inp, &["env"]));
    let home = home_of(inp);
    for var in [ENV_VAR, ENV_ALIAS] {
        let v = ss(env.get(var).unwrap_or(&Value::Null)).trim().to_string();
        if !v.is_empty() { return (expand_home(&v, &home), var.into()); }
    }
    let home_path = join_path(&home, CONFIG_NAME);
    if exists_of(inp, &home_path) { return (home_path, "home".into()); }
    let install_path = join_path(&root_of(inp), CONFIG_NAME);
    if exists_of(inp, &install_path) { return (install_path, "install".into()); }
    (home_path, "home".into())
}
fn resolve_oci(inp: &Map<String, Value>) -> (String, String) {
    let env = dct(&get(inp, &["env"]));
    let home = home_of(inp);
    for var in ["MBOT_OCI_CONFIG", "OCI_CONFIG"] {
        let v = ss(env.get(var).unwrap_or(&Value::Null)).trim().to_string();
        if !v.is_empty() { return (expand_home(&v, &home), var.into()); }
    }
    let candidates = [
        (join_path(&root_of(inp), "oci_config"), "root"),
        (join_path(&home, "oci_config"), "legacy"),
        (join_path(&join_path(&home, ".oci"), "config"), "sdk"),
    ];
    for (path, source) in &candidates {
        if exists_of(inp, path) { return (path.clone(), source.to_string()); }
    }
    (candidates[0].0.clone(), "root".into())
}
fn unquote(s: &str) -> String {
    let t = s.trim();
    let chars: Vec<char> = t.chars().collect();
    if chars.len() >= 2 && chars[0] == chars[chars.len() - 1] && (chars[0] == '\'' || chars[0] == '"') {
        let q = chars[0];
        let inner: String = chars[1..chars.len() - 1].iter().collect();
        return inner.replace(&format!("\\{}", q), &q.to_string());
    }
    t.into()
}
fn apply_env(cfg: &Map<String, Value>, env_v: &Value) -> (Map<String, Value>, Vec<String>) {
    let mut env = dct(env_v);
    let cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
    let bark = dct(cfg.get("bark").unwrap_or(&Value::Null));
    let pairs: [(&str, Value); 4] = [
        ("CF_EMAIL", cf.get("email").cloned().unwrap_or(Value::Null)),
        ("CF_KEY", cf.get("key").cloned().unwrap_or(Value::Null)),
        ("BARK_URL", bark.get("url").cloned().unwrap_or(Value::Null)),
        ("BARK_KEY", bark.get("key").cloned().unwrap_or(Value::Null)),
    ];
    let mut applied = vec![];
    for (var, val) in pairs {
        if truthy(&val) && !truthy(env.get(var).unwrap_or(&Value::Null)) {
            env.insert(var.into(), json!(ss(&val)));
            applied.push(var.into());
        }
    }
    (env, applied)
}
fn migrate_legacy(inp: &Map<String, Value>) -> Value {
    let mut cfg = dct(&empty_cfg());
    let env_lines = lines_of(inp, &["env_lines"]);
    let mut remaining: Vec<String> = vec![];
    let mut changed = false;
    let mut seen: Vec<String> = vec![];
    for raw in &env_lines {
        let s = raw.trim();
        let body = if let Some(b) = s.strip_prefix("export ") { b.trim() } else { s };
        let key = if body.contains('=') { body.split('=').next().unwrap_or("").trim().to_string() } else { String::new() };
        if (key == "CF_EMAIL" || key == "CF_KEY") && !seen.contains(&key) {
            seen.push(key.clone());
            let val = unquote(body.splitn(2, '=').nth(1).unwrap_or(""));
            if !val.is_empty() {
                let mut cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
                cf.insert(cf_key(&key.to_lowercase()).into(), json!(val));
                cfg.insert("cloudflare".into(), Value::Object(cf));
            }
            changed = true;
            continue;
        }
        remaining.push(raw.clone());
    }
    let oci_lines = lines_of(inp, &["oci_lines"]);
    if !oci_lines.is_empty() {
        let (mut profiles, err) = parse_ini_lines(&oci_lines);
        if !err.is_empty() {
            profiles = parse_block_lines(&oci_lines).0;
        }
        for (name, fields) in &profiles {
            if name.to_lowercase() == "cloudflare" {
                let mut cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
                for (k, v) in dct(fields) {
                    let key = cf_key(&k).to_string();
                    if truthy(&v) && !truthy(cf.get(&key).unwrap_or(&Value::Null)) {
                        cf.insert(key, v);
                    }
                }
                cfg.insert("cloudflare".into(), Value::Object(cf));
            } else {
                let mut oci = dct(cfg.get("oci").unwrap_or(&Value::Null));
                let mut profs = dct(oci.get("profiles").unwrap_or(&Value::Null));
                profs.insert(name.clone(), fields.clone());
                oci.insert("profiles".into(), Value::Object(profs));
                cfg.insert("oci".into(), Value::Object(oci));
            }
        }
    }
    let bark_in = dct(&get(inp, &["bark_data", "bark"]));
    let mut bark = Map::new();
    for k in ["url", "key", "enabled", "chat"] {
        if let Some(v) = bark_in.get(k) {
            if truthy(v) || k == "enabled" {
                bark.insert(k.into(), v.clone());
            }
        }
    }
    cfg.insert("bark".into(), Value::Object(bark));
    let calls = if changed { json!([{"call":"atomic_write_env","mode":"0600"}]) } else { json!([]) };
    let logs = if estage(inp) == "os" {
        json!([{"level":"warning","message":"迁移旧配置失败 / migrate failed"}])
    } else { json!([]) };
    json!({"ok":true,"config":Value::Object(cfg),"env_lines":remaining,
           "changed":changed,"calls":calls,"logs":logs})
}
fn migrate_install(inp: &Map<String, Value>) -> Value {
    let env = dct(&get(inp, &["env"]));
    let home = home_of(inp);
    let home_path = join_path(&home, CONFIG_NAME);
    let install_path = join_path(&root_of(inp), CONFIG_NAME);
    let state = dct(&get(inp, &["state"]));
    let explicit = {
        let a = ss(env.get(ENV_VAR).unwrap_or(&Value::Null)).trim().to_string();
        if !a.is_empty() { a } else { ss(env.get(ENV_ALIAS).unwrap_or(&Value::Null)).trim().to_string() }
    };
    let is_link = truthy(&get(inp, &["is_link"])) || truthy(state.get("is_link").unwrap_or(&Value::Null));
    let is_file = if has(inp, "is_file") {
        truthy(&get(inp, &["is_file"]))
    } else {
        truthy(state.get("is_file").unwrap_or(&json!(true)))
    };
    let reason = if !explicit.is_empty() { "explicit" }
        else if expand_home(&home_path, &home) == expand_home(&install_path, &home) { "same" }
        else if exists_of(inp, &home_path) || truthy(state.get("home_exists").unwrap_or(&Value::Null)) { "home_exists" }
        else if !(exists_of(inp, &install_path) || truthy(state.get("install_exists").unwrap_or(&Value::Null))) { "install_missing" }
        else if is_link { "link" }
        else if !is_file { "not_file" }
        else { "" };
    if !reason.is_empty() {
        return json!({"ok":true,"migrated":false,"reason":reason,
                      "from":install_path,"to":home_path,"calls":[],"logs":[]});
    }
    if estage(inp) == "os" {
        return json!({"ok":true,"migrated":false,"reason":"os_error",
                      "from":install_path,"to":home_path,"calls":[],
                      "logs":[{"level":"warning","message":"迁移安装配置失败 / migrate install failed"}]});
    }
    json!({"ok":true,"migrated":true,"reason":"","from":install_path,"to":home_path,
           "calls":[{"call":"replace","from":install_path,"to":home_path}],
           "logs":[{"level":"info","message":format!("已迁移配置到 {}", home_path)}]})
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    let r = match op {
        "mbot_config_constants" => {
            let mut comments_o = Map::new();
            for k in ["header", "oci", "cloudflare", "bark", "userinfo", "local", "azure", "ssh", "solusvm", "examples"] {
                comments_o.insert(k.into(), json!(comments(k)));
            }
            json!({"ok":true,"env_var":ENV_VAR,"env_alias":ENV_ALIAS,
                   "config_name":CONFIG_NAME,"blocks":BLOCKS,
                   "reserved_blocks":RESERVED,"txt_keys":ALLOWED,
                   "ini_order":INI_ORDER,"allowed_keys":ALLOWED,
                   "cf_map":{"cf_email":"email","cf_key":"key"},
                   "separator":"=".repeat(44),"comments":Value::Object(comments_o)})
        }
        "legacy_env_paths" => json!({"ok":true,"paths":[
            join_path(&root_of(inp), ".rbot-clone.env"),
            join_path(&root_of(inp), ".mbot.env"),
            join_path(&home_of(inp), ".rbot-clone.env"),
            join_path(&home_of(inp), ".mbot.env")]}),
        "legacy_txt_paths" => json!({"ok":true,"paths":[
            join_path(&root_of(inp), "M_bot_config.txt"),
            join_path(&home_of(inp), "M_bot_config.txt")]}),
        "home_config_path" => json!({"ok":true,"path":join_path(&home_of(inp), CONFIG_NAME)}),
        "resolve_config_path" => {
            let (path, source) = resolve_config(inp);
            json!({"ok":true,"path":path,"source":source})
        }
        "empty_config" => json!({"ok":true,"config":empty_cfg()}),
        "parse_config_bool" => json!({"ok":true,"value":parse_bool(&get(inp, &["value", "text"]))}),
        "parse_chat_value" => json!({"ok":true,"value":parse_chat(&get(inp, &["value", "text"]))}),
        "parse_config_block" => {
            let (profiles, values) = parse_block_lines(&lines_of(inp, &["lines", "text"]));
            json!({"ok":true,"profiles":Value::Object(profiles),"values":Value::Object(values)})
        }
        "parse_ini_profiles" => {
            let lines = lines_of(inp, &["lines", "text"]);
            if estage(inp) == "ini" {
                let (profiles, values) = parse_block_lines(&lines);
                json!({"ok":true,"profiles":Value::Object(profiles),
                       "values":Value::Object(values),"error":"Error","fallback":true})
            } else {
                let (profiles, err) = parse_ini_lines(&lines);
                if !err.is_empty() {
                    let (bp, bv) = parse_block_lines(&lines);
                    json!({"ok":true,"profiles":Value::Object(bp),
                           "values":Value::Object(bv),"error":err,"fallback":true})
                } else {
                    json!({"ok":true,"profiles":Value::Object(profiles),
                           "values":{},"error":"","fallback":false})
                }
            }
        }
        "load_mbot_config" => {
            let stage = estage(inp);
            if stage == "file_not_found" {
                json!({"ok":true,"config":empty_cfg(),"logs":[]})
            } else if stage == "os" {
                json!({"ok":true,"config":empty_cfg(),
                       "logs":[{"level":"warning","message":"读取配置失败 / load failed"}]})
            } else {
                let lines = lines_of(inp, &["lines", "text"]);
                let mut cfg = load_cfg(&lines);
                let oci = dct(cfg.get("oci").unwrap_or(&Value::Null));
                let profs = dct(oci.get("profiles").unwrap_or(&Value::Null));
                let has_marker = lines.iter().any(|x| block_marker(x).1.is_some());
                if profs.is_empty() && !has_marker {
                    let (profiles, err) = parse_ini_lines(&lines);
                    let known: Vec<String> = profiles.keys()
                        .filter(|p| p.to_lowercase() != "cloudflare").cloned().collect();
                    if !known.is_empty() && err.is_empty() {
                        let mut new_profs = Map::new();
                        for p in &known {
                            new_profs.insert(p.clone(), profiles[p].clone());
                        }
                        let mut oci2 = oci.clone();
                        oci2.insert("profiles".into(), Value::Object(new_profs));
                        cfg.insert("oci".into(), Value::Object(oci2));
                        for (p, fields) in &profiles {
                            if p.to_lowercase() == "cloudflare" {
                                let mut cf = dct(cfg.get("cloudflare").unwrap_or(&Value::Null));
                                for (k, v) in dct(fields) {
                                    if truthy(&v) {
                                        cf.entry(cf_key(&k).to_string()).or_insert(v);
                                    }
                                }
                                cfg.insert("cloudflare".into(), Value::Object(cf));
                            }
                        }
                    }
                }
                json!({"ok":true,"config":Value::Object(cfg),"logs":[]})
            }
        }
        "clean_config_value" => json!({"ok":true,"value":clean(&get(inp, &["value", "text"]))}),
        "require_config_value" => {
            let v = get(inp, &["value", "text"]);
            let e = require_err(&v);
            if !e.is_empty() {
                json!({"ok":false,"error":e,"value":""})
            } else {
                json!({"ok":true,"error":"","value":ss(&v).trim()})
            }
        }
        "profile_lines" => {
            let profiles = dct(&get(inp, &["profiles", "config"]));
            let mut order: Vec<String> = lst(&get(inp, &["order"])).iter().map(ss).collect();
            if order.is_empty() { order = INI_ORDER.iter().map(|s| s.to_string()).collect(); }
            let mut allowed: Vec<String> = lst(&get(inp, &["allowed"])).iter().map(ss).collect();
            if allowed.is_empty() { allowed = ALLOWED.iter().map(|s| s.to_string()).collect(); }
            let (lines, err) = profile_lines_list(&profiles, &order, &allowed);
            json!({"ok":err.is_empty(),"error":err,"lines":lines})
        }
        "flat_block_lines" => json!({"ok":true,"lines":flat_lines_list(&get(inp, &["values", "data", "config"]))}),
        "bark_block_lines" => json!({"ok":true,"lines":bark_lines_list(&get(inp, &["bark", "data", "config"]))}),
        "reserved_block" => {
            let block = {
                let b = ss(&get(inp, &["block"])).trim().to_string();
                if b.is_empty() { "azure".into() } else { b }
            };
            let data_v = get(inp, &["data", "config", "value"]);
            if !matches!(data_v, Value::Object(_)) {
                json!({"ok":false,"error":"预留区块必须是对象 / reserved block must be an object",
                       "block":block,"data":{}})
            } else {
                let mut out = dct(&data_v);
                if block == "azure" || block == "solusvm" {
                    if !matches!(out.get("profiles"), Some(Value::Object(_))) {
                        out.insert("profiles".into(), json!({}));
                    }
                }
                if block == "ssh" || block == "solusvm" {
                    if !matches!(out.get("values"), Some(Value::Object(_))) {
                        out.insert("values".into(), json!({}));
                    }
                }
                json!({"ok":true,"error":"","block":block,"data":Value::Object(out)})
            }
        }
        "save_mbot_config" => {
            let cfg = norm_cfg(&get(inp, &["config", "data"]));
            let path = {
                let p = ss(&get(inp, &["path"])).trim().to_string();
                if p.is_empty() { join_path(&home_of(inp), CONFIG_NAME) } else { p }
            };
            let (lines, err) = save_text(&cfg);
            if !err.is_empty() {
                json!({"ok":false,"error":err,"path":path,"text":"","lines":[],"calls":[]})
            } else if estage(inp) == "os" {
                let mut calls = lst(&atomic_calls(&path));
                calls.truncate(2);
                calls.push(json!({"call":"unlink_tmp"}));
                json!({"ok":false,"error":"写入配置失败 / save failed","path":path,
                       "text":"","lines":lines,"calls":calls})
            } else {
                json!({"ok":true,"error":"","path":path,
                       "text":format!("{}\n", lines.join("\n")),"lines":lines,
                       "calls":atomic_calls(&path)})
            }
        }
        "apply_config_env" => {
            let cfg = norm_cfg(&get(inp, &["config", "data"]));
            let (env, applied) = apply_env(&cfg, &get(inp, &["env"]));
            json!({"ok":true,"env":Value::Object(env),"applied":applied})
        }
        "write_oci_ini" => {
            let cfg = norm_cfg(&get(inp, &["config", "data"]));
            let mut profiles = dct(&get(inp, &["profiles"]));
            if profiles.is_empty() {
                let oci = dct(cfg.get("oci").unwrap_or(&Value::Null));
                profiles = dct(oci.get("profiles").unwrap_or(&Value::Null));
            }
            let path = {
                let p = ss(&get(inp, &["path"])).trim().to_string();
                if p.is_empty() { "/root/oci_config".into() } else { p }
            };
            let mut lines = vec!["# OCI 配置 / OCI configuration".to_string(),
                                 "# 由 M.Bot 维护 / maintained by M.Bot".into(), String::new()];
            let mut error = String::new();
            'outer: for name in sorted_keys(&profiles) {
                let fields = dct(profiles.get(&name).unwrap_or(&Value::Null));
                for k in sorted_keys(&fields) {
                    if !k.starts_with('_') && !ALLOWED.contains(&k.as_str())
                        && !clean(fields.get(&k).unwrap_or(&Value::Null)).is_empty() {
                        error = format!("未知配置键 / unknown key: {}", k);
                        break 'outer;
                    }
                }
                lines.push(format!("[{}]", name));
                let mut done: Vec<String> = vec![];
                for k in INI_ORDER {
                    if let Some(v) = fields.get(k) {
                        let e = require_err(v);
                        if !e.is_empty() { error = e; break 'outer; }
                        lines.push(format!("{} = {}", k, clean(v)));
                        done.push(k.into());
                    }
                }
                for k in sorted_keys(&fields) {
                    if done.contains(&k) || k.starts_with('_') { continue; }
                    let v = fields.get(&k).unwrap_or(&Value::Null);
                    let e = require_err(v);
                    if !e.is_empty() { error = e; break 'outer; }
                    lines.push(format!("{} = {}", k, clean(v)));
                }
                lines.push(String::new());
            }
            if !error.is_empty() {
                json!({"ok":false,"error":error,"path":path,"text":"","lines":[],"calls":[]})
            } else {
                if lines.last().map(|s| s.is_empty()).unwrap_or(false) { lines.pop(); }
                if estage(inp) == "os" {
                    let mut calls = lst(&atomic_calls(&path));
                    calls.truncate(2);
                    calls.push(json!({"call":"unlink_tmp"}));
                    json!({"ok":false,"error":"写入 OCI 配置失败 / write failed","path":path,
                           "text":"","lines":lines,"calls":calls})
                } else {
                    json!({"ok":true,"error":"","path":path,"text":lines.join("\n"),
                           "lines":lines,"calls":atomic_calls(&path)})
                }
            }
        }
        "unquote_env_value" => json!({"ok":true,"value":unquote(&ss(&get(inp, &["value", "text"])))}),
        "default_bark_path" => {
            let env = dct(&get(inp, &["env"]));
            let mut base = ss(&get(inp, &["data_dir"])).trim().to_string();
            if base.is_empty() {
                base = ss(env.get("MBOT_WEB_DATA_DIR").unwrap_or(&Value::Null)).trim().to_string();
            }
            if base.is_empty() { base = "~/workspace/rbot-clone/web/data".into(); }
            json!({"ok":true,"path":join_path(&expand_home(&base, &home_of(inp)), "bark.json")})
        }
        "migrate_legacy_config" => migrate_legacy(inp),
        "oci_write_path" => {
            let env = dct(&get(inp, &["env"]));
            let mut out = None;
            for var in ["MBOT_OCI_CONFIG", "OCI_CONFIG"] {
                let v = ss(env.get(var).unwrap_or(&Value::Null)).trim().to_string();
                if !v.is_empty() {
                    out = Some(json!({"ok":true,"path":expand_home(&v, &home_of(inp)),"source":var}));
                    break;
                }
            }
            out.unwrap_or_else(|| json!({"ok":true,"path":join_path(&root_of(inp), "oci_config"),"source":"root"}))
        }
        "resolve_oci_path" => {
            let (path, source) = resolve_oci(inp);
            json!({"ok":true,"path":path,"source":source})
        }
        "migrate_install_config" => migrate_install(inp),
        "bootstrap_mbot_config" => {
            let state = dct(&get(inp, &["state"]));
            let errors = dct(&get(inp, &["errors"]));
            let mut calls: Vec<Value> = vec![];
            let mut logs: Vec<Value> = vec![];
            let mig = migrate_install(inp);
            calls.extend(lst(mig.get("calls").unwrap_or(&Value::Null)));
            logs.extend(lst(mig.get("logs").unwrap_or(&Value::Null)));
            let (resolved_path, _) = resolve_config(inp);
            let path = {
                let p = ss(state.get("path").unwrap_or(&Value::Null)).trim().to_string();
                if p.is_empty() { resolved_path } else { p }
            };
            let cfg_in = {
                let c = get(inp, &["config"]);
                if !truthy(&c) { state.get("config").cloned().unwrap_or(Value::Null) } else { c }
            };
            let mut cfg = norm_cfg(&cfg_in);
            let mut migrated = truthy(mig.get("migrated").unwrap_or(&Value::Null));
            if !truthy(state.get("target_exists").unwrap_or(&Value::Null)) {
                let txt = state.get("txt_lines").cloned().unwrap_or(Value::Null);
                let env_lines = state.get("env_lines").cloned().unwrap_or(Value::Null);
                let txt_first: Option<Vec<String>> = match &txt {
                    Value::Array(a) if !a.is_empty() => match &a[0] {
                        Value::Array(inner) => Some(inner.iter().map(ss).collect()),
                        _ => None,
                    },
                    _ => None,
                };
                if let Some(first) = txt_first {
                    cfg = load_cfg(&first);
                    if ss(errors.get("save").unwrap_or(&Value::Null)) == "os" {
                        logs.push(json!({"level":"warning","message":"保存迁移配置失败 / save migrated failed"}));
                    } else {
                        calls.push(json!({"call":"save","path":path}));
                        migrated = true;
                    }
                } else if matches!(&env_lines, Value::Array(a) if !a.is_empty()) {
                    let first = lst(&env_lines)[0].clone();
                    let mut sub = Map::new();
                    sub.insert("env_lines".into(), if matches!(first, Value::Array(_)) { first } else { env_lines.clone() });
                    sub.insert("oci_lines".into(), state.get("oci_lines").cloned().unwrap_or(json!([])));
                    sub.insert("bark_data".into(), state.get("bark_data").cloned().unwrap_or(json!({})));
                    let m = migrate_legacy(&sub);
                    cfg = norm_cfg(m.get("config").unwrap_or(&Value::Null));
                    calls.extend(lst(m.get("calls").unwrap_or(&Value::Null)));
                    if ss(errors.get("save").unwrap_or(&Value::Null)) == "os" {
                        logs.push(json!({"level":"warning","message":"保存迁移配置失败 / save migrated failed"}));
                    } else {
                        calls.push(json!({"call":"save","path":path}));
                        migrated = true;
                    }
                }
            }
            let (env, applied) = apply_env(&cfg, &get(inp, &["env"]));
            let oci = dct(cfg.get("oci").unwrap_or(&Value::Null));
            let profs = dct(oci.get("profiles").unwrap_or(&Value::Null));
            if !profs.is_empty() {
                if ss(errors.get("oci_write").unwrap_or(&Value::Null)) == "os" {
                    logs.push(json!({"level":"warning","message":"写入 OCI 配置失败 / write oci failed"}));
                } else {
                    calls.push(json!({"call":"write_oci_ini","path":resolve_oci(inp).0}));
                }
            }
            json!({"ok":true,"config":Value::Object(cfg),"path":path,"migrated":migrated,
                   "env":Value::Object(env),"applied":applied,"calls":calls,"logs":logs})
        }
        _ => return None,
    };
    Some(r)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bool_chat() {
        assert!(parse_bool(&json!("yes")));
        assert!(!parse_bool(&json!("no")));
        assert_eq!(parse_chat(&json!(" 42 ")), json!(42));
        assert_eq!(parse_chat(&json!("x")), json!("x"));
    }
    #[test]
    fn block_parse() {
        let (p, v) = parse_block_lines(&["[DEFAULT]".into(), "user=u1".into(), "top=1".into()]);
        assert_eq!(p["DEFAULT"]["user"], json!("u1"));
        assert!(v.is_empty());
    }
    #[test]
    fn clean_require() {
        assert_eq!(clean(&json!(" a\r\nb ")), "ab");
        assert!(!require_err(&json!("a\nb")).is_empty());
    }
    #[test]
    fn empty_shape() {
        let c = empty_cfg();
        assert!(c["oci"]["profiles"].is_object());
        assert!(c["solusvm"]["values"].is_object());
    }
}

fn main() {
    let mut buf = String::new();
    let mut limited = std::io::stdin().take(1024 * 1024 + 1);
    let _ = limited.read_to_string(&mut buf);
    let fail = |code: &str, msg: &str| -> ! {
        println!("{}", json!({"ok":false,"error":{"code":code,"message":msg}}));
        std::process::exit(1);
    };
    if buf.len() > 1024 * 1024 {
        fail("bad_input", "input exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    let obj = match &req {
        Value::Object(o) => o.clone(),
        _ => fail("bad_input", "request must be an object"),
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(obj.get("op").unwrap_or(&Value::Null));
    let input = match obj.get("input") {
        Some(Value::Object(o)) => o.clone(),
        Some(_) => fail("bad_input", "input must be an object"),
        None => Map::new(),
    };
    match dispatch(&op, &input) {
        Some(result) => println!("{}", json!({"schema_version":1,"op":op,"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}
