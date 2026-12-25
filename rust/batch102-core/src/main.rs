//! Batch102 handlers_client middle2 pure logic (VERSION 3.52, zh).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic fixtures;
//! credentials as presence only, private key first-line type only.
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::io::Read;

const REQUIRED_KEYS: [&str; 5] = ["user", "fingerprint", "tenancy", "region", "key_file"];
const ALLOWED_KEYS: [&str; 9] = [
    "user", "fingerprint", "tenancy", "region", "key_file", "pass_phrase",
    "compartment", "compartment_id", "security_token_file",
];
const DEFAULT_TARGET: &str = "~/.oci/config";
const LEGACY_PATH: &str = "./oci_config";
const SDK_PATH: &str = "/root/.oci/config";
const THREE_PATHS: [&str; 3] = [DEFAULT_TARGET, SDK_PATH, LEGACY_PATH];
const DEFAULT_HOME: &str = "~/.oci";

fn s(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn present(v: &Value) -> bool {
    match v {
        Value::Object(o) => truthy(o.get("present").unwrap_or(&Value::Null)),
        Value::String(t) => !t.trim().is_empty(),
        _ => truthy(v),
    }
}
fn profile_ok(name: &str) -> bool {
    let mut chars = name.chars();
    match chars.next() {
        Some(c) if c.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    name.chars()
        .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-'))
}
fn normpath(p: &str) -> String {
    let absolute = p.starts_with('/');
    let mut parts: Vec<&str> = Vec::new();
    for comp in p.split('/') {
        match comp {
            "" | "." => {}
            ".." => {
                if parts.last().map(|l| *l != "..").unwrap_or(false) {
                    parts.pop();
                } else if !absolute {
                    parts.push(comp);
                }
            }
            _ => parts.push(comp),
        }
    }
    let mut out = if absolute { "/".to_string() } else { String::new() };
    out.push_str(&parts.join("/"));
    if out.is_empty() {
        out = if absolute { "/".into() } else { ".".into() };
    }
    out
}
fn abspath(p: &str, cwd: &str) -> String {
    if !p.starts_with('/') && !cwd.is_empty() {
        normpath(&format!("{}/{}", cwd.trim_end_matches('/'), p))
    } else {
        normpath(p)
    }
}
fn err_stage(inp: &Value) -> Option<String> {
    let stage = s(get(inp, "error_stage"));
    if !stage.is_empty() {
        return Some(stage.to_string());
    }
    if truthy(get(inp, "error")) {
        return Some("other".into());
    }
    None
}
fn fields_of(inp: &Value) -> Map<String, Value> {
    match get(inp, "fields") {
        Value::Object(o) => o.clone(),
        _ => Map::new(),
    }
}
fn field_str(fields: &Map<String, Value>, key: &str) -> String {
    match fields.get(key) {
        Some(Value::String(t)) => t.trim().to_string(),
        _ => String::new(),
    }
}
fn render_fields(fields: &Map<String, Value>) -> Value {
    let mut out = Map::new();
    for (k, v) in fields {
        if k == "pass_phrase" {
            out.insert(k.clone(), json!({"present": present(v)}));
        } else {
            out.insert(k.clone(), v.clone());
        }
    }
    Value::Object(out)
}
fn cfg_profiles(cfg: &Value) -> Vec<String> {
    match cfg.get("profiles") {
        Some(Value::Array(a)) => a
            .iter()
            .filter_map(|v| v.as_str().map(|t| t.to_string()))
            .collect(),
        _ => Vec::new(),
    }
}
fn opt_path(inp: &Value) -> Option<String> {
    match get(inp, "path") {
        Value::String(t) if !t.is_empty() => Some(t.clone()),
        _ => None,
    }
}
fn py_scalar(v: &Value) -> String {
    match v {
        Value::String(t) => t.trim().to_string(),
        Value::Bool(b) => if *b { "True" } else { "False" }.into(),
        Value::Null => "None".into(),
        Value::Number(n) => n.to_string(),
        _ => v.to_string(),
    }
}

fn free_profile_name(inp: &Value) -> Value {
    let base_raw = get(inp, "base");
    let base = if truthy(base_raw) {
        s(base_raw)
    } else {
        s(get(inp, "profile"))
    }
    .to_string();
    let mut taken: BTreeSet<String> = BTreeSet::new();
    match get(inp, "taken") {
        Value::Array(a) => {
            for t in a {
                if let Some(t) = t.as_str() {
                    taken.insert(t.to_string());
                }
            }
        }
        Value::Object(o) => {
            for k in o.keys() {
                taken.insert(k.clone());
            }
        }
        _ => {}
    }
    let mut name = Value::Null;
    if profile_ok(&format!("{base}_2")) {
        let mut n = 2u64;
        while taken.contains(&format!("{base}_{n}")) {
            n += 1;
        }
        name = json!(format!("{base}_{n}"));
    }
    json!({"ok": true, "name": name, "base": base,
           "taken_count": taken.len()})
}

struct CandEntry {
    sections: Vec<String>,
    error: bool,
    missing: bool,
}
fn candidate_entry(val: &Value) -> CandEntry {
    match val {
        Value::Array(a) => CandEntry {
            sections: a
                .iter()
                .filter_map(|v| v.as_str().map(|t| t.to_string()))
                .collect(),
            error: false,
            missing: false,
        },
        Value::Object(_) => {
            let names = match get(val, "sections") {
                Value::Object(o) => o.keys().cloned().collect(),
                Value::Array(a) => a
                    .iter()
                    .filter_map(|v| v.as_str().map(|t| t.to_string()))
                    .collect(),
                _ => Vec::new(),
            };
            CandEntry {
                sections: names,
                error: truthy(get(val, "error")),
                missing: truthy(get(val, "missing")),
            }
        }
        _ => CandEntry {
            sections: Vec::new(),
            error: false,
            missing: true,
        },
    }
}
fn candidate_map(inp: &Value) -> Vec<(String, CandEntry)> {
    let mut out: Vec<(String, CandEntry)> = Vec::new();
    match get(inp, "candidates") {
        Value::Object(o) => {
            for (path, val) in o {
                out.push((path.clone(), candidate_entry(val)));
            }
        }
        Value::Array(a) => {
            for item in a {
                if let Some(path) = item.get("path").and_then(|v| v.as_str()) {
                    out.push((path.to_string(), candidate_entry(item)));
                }
            }
        }
        _ => {}
    }
    let secs = get(inp, "sections");
    if secs.is_array() || secs.is_object() {
        let path = {
            let p = s(get(inp, "path"));
            if p.is_empty() { DEFAULT_TARGET } else { p }
        }
        .to_string();
        if !out.iter().any(|(p, _)| *p == path) {
            let entry = candidate_entry(&json!({
                "sections": secs.clone(), "error": get(inp, "error").clone()
            }));
            out.push((path, entry));
        }
    }
    out
}

fn profile_exists(inp: &Value) -> Value {
    let profile = s(get(inp, "profile")).to_string();
    let path = s(get(inp, "path")).to_string();
    let paths: Vec<String> = if path.is_empty() {
        THREE_PATHS.iter().map(|p| p.to_string()).collect()
    } else {
        vec![path]
    };
    let cand = candidate_map(inp);
    let mut checked: Vec<String> = Vec::new();
    let mut found_in = Value::Null;
    for p in &paths {
        checked.push(p.clone());
        let entry = cand.iter().find(|(cp, _)| cp == p).map(|(_, e)| e);
        match entry {
            None => continue,
            Some(e) if e.missing || e.error => continue,
            Some(e) => {
                if e.sections.contains(&profile) {
                    found_in = json!(p);
                    break;
                }
            }
        }
    }
    json!({"ok": true, "exists": !found_in.is_null(), "profile": profile,
           "checked": checked, "found_in": found_in})
}

fn is_default_target(inp: &Value) -> Value {
    let managed = {
        let m = get(inp, "managed");
        let m = if truthy(m) { s(m) } else { s(get(inp, "managed_path")) };
        if m.is_empty() { DEFAULT_TARGET } else { m }
    }
    .to_string();
    let target = {
        let t = get(inp, "target");
        let t = if truthy(t) { s(t) } else { s(get(inp, "path")) };
        if t.is_empty() { DEFAULT_TARGET } else { t }
    }
    .to_string();
    let cwd = s(get(inp, "cwd"));
    let m_abs = abspath(&managed, cwd);
    let t_abs = abspath(&target, cwd);
    let is_def = err_stage(inp).is_none() && m_abs == t_abs;
    json!({"ok": true, "is_default": is_def, "managed": m_abs,
           "target": t_abs})
}

fn header_name(line: &str) -> Option<String> {
    let t = line.trim();
    if t.len() >= 2 && t.starts_with('[') && t.ends_with(']') {
        Some(t[1..t.len() - 1].trim().to_string())
    } else {
        None
    }
}

fn remove_profile(inp: &Value) -> Value {
    let profile = s(get(inp, "profile")).to_string();
    let path = opt_path(inp);
    let target = path.clone().unwrap_or_else(|| DEFAULT_TARGET.into());
    let (lines, mut exists): (Vec<String>, bool) =
        match get(inp, "lines") {
            Value::Array(a) => (
                a.iter().map(|v| s(v).to_string()).collect(),
                true,
            ),
            _ => match get(inp, "text") {
                Value::String(t) => {
                    (t.split('\n').map(|l| l.to_string()).collect(), true)
                }
                _ => (Vec::new(), truthy(get(inp, "target_exists"))),
            },
        };
    if get(inp, "target_exists") == &json!(false) {
        exists = false;
    }
    let cfg = get(inp, "cfg").clone();
    let profiles = cfg_profiles(&cfg);
    let mut base = json!({"ok": true, "removed": false, "profile": profile,
        "target": target, "output_lines": lines,
        "output_text": lines.join("\n"), "calls": [],
        "cfg_profiles": profiles, "cfg_saved": false, "reason": null});
    if !exists {
        base["reason"] = json!("missing");
        return base;
    }
    let stage = err_stage(inp);
    if stage.is_some() && path.is_some() {
        base["reason"] = json!("write_error");
        return base;
    }
    let mut out: Vec<String> = Vec::new();
    let mut skipping = false;
    let mut removed = false;
    for line in &lines {
        if let Some(name) = header_name(line) {
            if name == profile {
                skipping = true;
                removed = true;
                continue;
            }
            skipping = false;
        }
        if !skipping {
            out.push(line.clone());
        }
    }
    if !removed {
        base["reason"] = json!("not_found");
        return base;
    }
    base["removed"] = json!(true);
    base["output_text"] = json!(out.join("\n"));
    base["output_lines"] = json!(out);
    let mut calls = vec![format!("atomic_write:{target}:0600")];
    let is_default = match get(inp, "is_default") {
        Value::Null => path.is_none(),
        v => truthy(v),
    };
    if path.is_none() && is_default {
        let kept: Vec<String> = profiles
            .iter()
            .filter(|p| **p != profile)
            .cloned()
            .collect();
        base["cfg_profiles"] = json!(kept);
        if stage.as_deref() == Some("os") {
            calls.push("cfg_save_failed_swallowed".into());
        } else {
            base["cfg_saved"] = json!(true);
            calls.push("cfg_save".into());
        }
    }
    base["calls"] = json!(calls);
    base
}

fn has_section_ci(inp: &Value) -> Value {
    let section = {
        let sec = get(inp, "section");
        let sec = if truthy(sec) { s(sec) } else { s(get(inp, "profile")) };
        if sec.is_empty() { "cloudflare" } else { sec }
    }
    .to_string();
    let path = {
        let p = s(get(inp, "path"));
        if p.is_empty() { DEFAULT_TARGET } else { p }
    }
    .to_string();
    let names: Vec<String> = match get(inp, "sections") {
        Value::Object(o) => o.keys().cloned().collect(),
        Value::Array(a) => a
            .iter()
            .filter_map(|v| v.as_str().map(|t| t.to_string()))
            .collect(),
        _ => Vec::new(),
    };
    if get(inp, "path_exists") == &json!(false) || err_stage(inp).is_some() {
        return json!({"ok": true, "has": false, "section": section,
                      "path": path, "matched": null});
    }
    let matched = names
        .iter()
        .find(|n| n.to_lowercase() == section.to_lowercase())
        .cloned();
    json!({"ok": true, "has": matched.is_some(), "section": section,
           "path": path, "matched": matched})
}

fn append_block(inp: &Value) -> Value {
    let block = s(get(inp, "block")).to_string();
    let path = {
        let p = get(inp, "path");
        let p = if truthy(p) { s(p) } else { s(get(inp, "target")) };
        if p.is_empty() { DEFAULT_TARGET } else { p }
    }
    .to_string();
    let parent = {
        let par = s(get(inp, "parent"));
        if !par.is_empty() {
            par.to_string()
        } else if let Some(idx) = path.rfind('/') {
            path[..idx].to_string()
        } else {
            ".".into()
        }
    };
    let block_lines = if block.is_empty() {
        0
    } else {
        block.matches('\n').count() + 1
    };
    json!({"ok": true, "target": path, "parent": parent,
           "lock": format!("{path}.lock"), "block_lines": block_lines,
           "calls": [format!("makedirs:{parent}:0700"),
                     format!("flock:{path}.lock"), "append_block_locked"]})
}

fn append_block_locked(inp: &Value) -> Value {
    let block = s(get(inp, "block")).to_string();
    let target = {
        let t = get(inp, "target");
        let t = if truthy(t) { s(t) } else { s(get(inp, "path")) };
        if t.is_empty() { DEFAULT_TARGET } else { t }
    }
    .to_string();
    let legacy = {
        let l = s(get(inp, "legacy_path"));
        if l.is_empty() { LEGACY_PATH } else { l }
    }
    .to_string();
    let sdk = {
        let l = s(get(inp, "sdk_path"));
        if l.is_empty() { SDK_PATH } else { l }
    }
    .to_string();
    let cwd = s(get(inp, "cwd"));
    let mut existing = s(get(inp, "existing")).to_string();
    let mut base = json!({"ok": true, "appended": false, "target": target,
        "source": null, "copied_from": null, "sep": "",
        "content": existing, "calls": [], "reason": null});
    if abspath(&target, cwd) == abspath(&legacy, cwd) {
        base["reason"] = json!("same_as_legacy");
        return base;
    }
    let source: Option<String> = if truthy(get(inp, "legacy_exists")) {
        Some(legacy.clone())
    } else if truthy(get(inp, "sdk_exists")) {
        Some(sdk.clone())
    } else {
        None
    };
    base["source"] = json!(source);
    let is_default = match get(inp, "is_default") {
        Value::Null => abspath(&target, cwd) == abspath(DEFAULT_TARGET, cwd),
        v => truthy(v),
    };
    let mut calls: Vec<String> = Vec::new();
    if is_default && !truthy(get(inp, "target_exists")) {
        if let Some(src) = &source {
            base["copied_from"] = json!(src);
            calls.push(format!("copy:{src}->{target}"));
            if existing.is_empty() {
                if let Value::String(sc) = get(inp, "source_content") {
                    existing = sc.clone();
                }
            }
        }
    }
    let sep = if existing.is_empty() || existing.ends_with("\n\n") {
        ""
    } else if existing.ends_with('\n') {
        "\n"
    } else {
        "\n\n"
    };
    let block_out = if block.ends_with('\n') || block.is_empty() {
        block.clone()
    } else {
        format!("{block}\n")
    };
    let content = format!("{existing}{sep}{block_out}");
    calls.push(format!("append:{target}"));
    calls.push(format!("chmod:{target}:0600"));
    base["appended"] = json!(true);
    base["sep"] = json!(sep);
    base["content"] = json!(content);
    base["calls"] = json!(calls);
    base
}

fn commit_cf(inp: &Value) -> Value {
    let cf = get(inp, "cloudflare").clone();
    let pick = |keys: &[&str]| -> bool {
        for k in keys {
            let v = get(&cf, k);
            if !v.is_null() {
                return present(v);
            }
        }
        false
    };
    let token = pick(&["token_present", "token", "cf_token"]);
    let key = pick(&["key_present", "key", "cf_key", "cf_account_key"]);
    let email = pick(&["email_present", "email", "cf_email"]);
    let path = opt_path(inp);
    let target = path.clone().unwrap_or_else(|| DEFAULT_TARGET.into());
    let mut base = json!({"ok": true, "status": "empty", "saved": false,
        "target": target, "lines": [], "calls": [],
        "present": {"token": token, "key": key, "email": email}});
    if !(token || (key && email)) {
        return base;
    }
    let mut has_target = truthy(get(inp, "has_target"));
    if path.is_none() && !truthy(get(inp, "target_exists")) {
        if truthy(get(inp, "has_legacy")) || truthy(get(inp, "has_sdk")) {
            has_target = true;
        }
    }
    if has_target {
        base["status"] = json!("exists");
        return base;
    }
    let mut lines = vec!["[cloudflare]".to_string()];
    if token {
        lines.push("cf_token=***".into());
    }
    if key {
        lines.push("cf_key=***".into());
    }
    if email {
        lines.push("cf_email=***".into());
    }
    base["status"] = json!("saved");
    base["saved"] = json!(true);
    base["lines"] = json!(lines);
    base["calls"] = json!([format!("append_block:{target}")]);
    base
}

fn append_profile(inp: &Value) -> Value {
    let profile = s(get(inp, "profile")).to_string();
    let fields = fields_of(inp);
    let path = opt_path(inp);
    let target = path.clone().unwrap_or_else(|| DEFAULT_TARGET.into());
    let cfg = get(inp, "cfg").clone();
    let profiles = cfg_profiles(&cfg);
    let mut base = json!({"ok": true, "written": false, "status": null,
        "profile": profile, "target": target, "lines": [], "calls": [],
        "cfg_profiles": profiles, "cfg_saved": false, "error": null,
        "error_stage": null});
    let unknown: Vec<String> = fields
        .keys()
        .filter(|k| !ALLOWED_KEYS.contains(&k.as_str()))
        .cloned()
        .collect();
    if !unknown.is_empty() {
        base["status"] = json!("value_error");
        base["error_stage"] = json!("value");
        base["error"] = json!(format!("未知字段：{}", unknown.join(", ")));
        return base;
    }
    for (k, v) in &fields {
        if let Value::String(t) = v {
            if t.contains('\n') || t.contains('\r') {
                base["status"] = json!("value_error");
                base["error_stage"] = json!("value");
                base["error"] = json!(format!("字段 {k} 的值不能包含换行。"));
                return base;
            }
        }
    }
    if !profile_ok(&profile) {
        base["status"] = json!("value_error");
        base["error_stage"] = json!("value");
        base["error"] = json!(format!("profile 名不合法：{profile}"));
        return base;
    }
    let exists = if path.is_some() {
        truthy(get(inp, "exists_target"))
    } else {
        truthy(get(inp, "exists_any"))
    };
    if exists {
        base["status"] = json!("exists");
        return base;
    }
    let mut lines = vec![format!("[{profile}]")];
    for k in ALLOWED_KEYS {
        let Some(v) = fields.get(k) else { continue };
        if k == "pass_phrase" {
            if present(v) {
                lines.push("pass_phrase=***".into());
            }
            continue;
        }
        lines.push(format!("{k}={}", py_scalar(v)));
    }
    let mut calls = vec![format!("append_block:{target}")];
    base["written"] = json!(true);
    base["status"] = json!("written");
    base["lines"] = json!(lines);
    let is_default = match get(inp, "is_default") {
        Value::Null => path.is_none(),
        v => truthy(v),
    };
    if path.is_none() && is_default {
        let mut kept = profiles.clone();
        if !profile.is_empty() && !kept.contains(&profile) {
            kept.push(profile.clone());
        }
        base["cfg_profiles"] = json!(kept);
        if err_stage(inp).as_deref() == Some("os") {
            calls.push("cfg_save_failed_swallowed".into());
        } else {
            base["cfg_saved"] = json!(true);
            calls.push("cfg_save".into());
        }
    }
    base["calls"] = json!(calls);
    base
}

fn expand_home(p: &str, home: &str) -> String {
    let parent = match home.rfind('/') {
        Some(idx) => &home[..idx],
        None => "~",
    };
    if p == "~" {
        parent.to_string()
    } else if let Some(rest) = p.strip_prefix("~/") {
        format!("{parent}/{rest}")
    } else {
        p.to_string()
    }
}

fn normalize_key_file(inp: &Value) -> Value {
    let profile = s(get(inp, "profile")).to_string();
    let fields = fields_of(inp);
    let home = {
        let h = s(get(inp, "home"));
        if h.is_empty() { DEFAULT_HOME } else { h }
    }
    .to_string();
    let mut original = field_str(&fields, "key_file");
    if original.is_empty() {
        original = s(get(inp, "key_file")).trim().to_string();
    }
    let mut base = json!({"ok": true, "valid": false, "profile": profile,
        "original": original, "key_file": null,
        "fields": render_fields(&fields), "renamed": false, "error": null});
    if original.is_empty() || !original.to_lowercase().ends_with(".pem") {
        base["error"] = json!("key_file 必须是 .pem 文件。");
        return base;
    }
    let expanded = expand_home(&original, &home);
    let home_norm = normpath(&home);
    let exp_norm = normpath(&expanded);
    let normalized =
        if exp_norm == home_norm || exp_norm.starts_with(&format!("{home_norm}/")) {
            original.clone()
        } else {
            format!("{home}/{profile}.pem")
        };
    let mut new_fields = fields.clone();
    new_fields.insert("key_file".into(), json!(normalized));
    base["valid"] = json!(true);
    base["renamed"] = json!(normalized != original);
    base["key_file"] = json!(normalized);
    base["fields"] = render_fields(&new_fields);
    base
}

fn valid_pem(inp: &Value) -> Value {
    let first_raw = get(inp, "first_line");
    let first = if truthy(first_raw) {
        s(first_raw)
    } else {
        s(get(inp, "line"))
    }
    .trim()
    .to_string();
    if err_stage(inp).is_some() {
        return json!({"ok": true, "valid": false});
    }
    let valid = first.starts_with("-----BEGIN") && first.contains("PRIVATE KEY-----");
    json!({"ok": true, "valid": valid})
}

fn maybe_copy_key(inp: &Value) -> Value {
    let original = s(get(inp, "original")).trim().to_string();
    let new = s(get(inp, "new")).trim().to_string();
    let home = {
        let h = s(get(inp, "home"));
        if h.is_empty() { DEFAULT_HOME } else { h }
    }
    .to_string();
    let state = get(inp, "state").clone();
    let flag = |name: &str, default: bool| -> bool {
        let v = get(inp, name);
        if !v.is_null() {
            truthy(v)
        } else {
            let sv = get(&state, name);
            if sv.is_null() { default } else { truthy(sv) }
        }
    };
    let mut base = json!({"ok": true, "copied": false,
        "original": original, "new": new, "reason": null, "calls": []});
    let fail = |base: &mut Value, reason: &str| {
        base["reason"] = json!(reason);
    };
    if flag("new_is_link", false) {
        fail(&mut base, "new_is_link");
        return base;
    }
    if flag("new_exists", false) {
        base["copied"] = json!(true);
        fail(&mut base, "exists");
        return base;
    }
    if !flag("original_exists", true) {
        fail(&mut base, "original_missing");
        return base;
    }
    if flag("original_is_link", false) {
        fail(&mut base, "original_is_link");
        return base;
    }
    if !original.to_lowercase().ends_with(".pem")
        || !new.to_lowercase().ends_with(".pem")
    {
        fail(&mut base, "not_pem");
        return base;
    }
    let expanded = normpath(&expand_home(&new, &home));
    let home_norm = normpath(&home);
    if !(expanded == home_norm || expanded.starts_with(&format!("{home_norm}/"))) {
        fail(&mut base, "outside_home");
        return base;
    }
    let valid = {
        let v = get(inp, "valid");
        if !v.is_null() {
            truthy(v)
        } else {
            let sv = get(&state, "valid");
            if sv.is_null() { true } else { truthy(sv) }
        }
    };
    if !valid {
        fail(&mut base, "invalid_pem");
        return base;
    }
    if err_stage(inp).as_deref() == Some("os") {
        fail(&mut base, "os_error");
        return base;
    }
    base["copied"] = json!(true);
    base["reason"] = json!("copied");
    base["calls"] = json!([
        format!("copy:{original}->{new}"),
        format!("chmod:{new}:0600")
    ]);
    base
}

fn parsed_profiles(inp: &Value) -> Vec<Value> {
    if let Value::Array(a) = get(inp, "profiles") {
        if !a.is_empty() {
            return a.iter().filter(|p| p.is_object()).cloned().collect();
        }
    }
    let parsed = get(inp, "parsed");
    if parsed.is_object() {
        if let Value::Array(a) = get(parsed, "profiles") {
            if a.first().map(|p| p.is_object()).unwrap_or(false) {
                return a.iter().filter(|p| p.is_object()).cloned().collect();
            }
        }
        return vec![json!({
            "profile": get(parsed, "profile").clone(),
            "fields": if get(parsed, "fields").is_object() {
                get(parsed, "fields").clone()
            } else { json!({}) },
            "missing": if get(parsed, "missing").is_array() {
                get(parsed, "missing").clone()
            } else { json!([]) },
        })];
    }
    Vec::new()
}

fn prepare_profiles(inp: &Value) -> Value {
    let items = parsed_profiles(inp);
    let mut identities: BTreeSet<String> = BTreeSet::new();
    if let Value::Array(a) = get(inp, "identities") {
        for it in a {
            match it {
                Value::String(t) => {
                    identities.insert(t.clone());
                }
                Value::Object(_) => {
                    identities.insert(format!(
                        "{}|{}",
                        s(get(it, "tenancy")).trim(),
                        s(get(it, "user")).trim()
                    ));
                }
                _ => {}
            }
        }
    }
    let names_raw = {
        let n = get(inp, "names");
        if truthy(n) { n.clone() } else { get(inp, "taken").clone() }
    };
    let mut taken: BTreeSet<String> = BTreeSet::new();
    if let Value::Array(a) = &names_raw {
        for n in a {
            if let Some(n) = n.as_str() {
                taken.insert(n.to_string());
            }
        }
    }
    let known_raw = get(inp, "known").clone();
    let exists_raw = get(inp, "exists").clone();
    let home = {
        let h = s(get(inp, "home"));
        if h.is_empty() { DEFAULT_HOME } else { h }
    }
    .to_string();
    if let Some(first) = items.first() {
        if let Value::Array(m) = get(first, "missing") {
            if !m.is_empty() {
                let parts: Vec<String> = m.iter().map(|v| py_scalar(v)).collect();
                return json!({"ok": true, "prepared": [], "skipped": [],
                    "error": format!("缺少字段：{}", parts.join(", ")),
                    "taken": taken.iter().collect::<Vec<_>>()});
            }
        }
    }
    let mut prepared: Vec<Value> = Vec::new();
    let mut skipped: Vec<Value> = Vec::new();
    for item in &items {
        let profile = s(get(item, "profile")).to_string();
        let fields: Map<String, Value> = match get(item, "fields") {
            Value::Object(o) => o.clone(),
            _ => Map::new(),
        };
        let tenancy = field_str(&fields, "tenancy");
        let user = field_str(&fields, "user");
        if identities.contains(&format!("{tenancy}|{user}")) {
            skipped.push(json!({"profile": profile,
                                "reason": "identity_exists"}));
            continue;
        }
        let exists = match &exists_raw {
            Value::Object(o) => truthy(o.get(&profile).unwrap_or(&Value::Null)),
            v => truthy(v),
        };
        let mut final_name = profile.clone();
        let mut renamed = false;
        if exists || taken.contains(&profile) {
            let known = match &known_raw {
                Value::Array(a) => a.iter().any(|v| s(v) == profile),
                Value::Object(o) => {
                    truthy(o.get(&profile).unwrap_or(&Value::Null))
                }
                v => truthy(v),
            };
            if !known {
                skipped.push(json!({"profile": profile,
                                    "reason": "exists_unknown"}));
                continue;
            }
            let free = free_profile_name(&json!({
                "base": profile,
                "taken": taken.iter().collect::<Vec<_>>()
            }));
            match free["name"].as_str() {
                Some(n) => {
                    final_name = n.to_string();
                    renamed = true;
                }
                None => {
                    skipped.push(json!({"profile": profile,
                                        "reason": "no_free_name"}));
                    continue;
                }
            }
        }
        let norm = normalize_key_file(&json!({
            "profile": final_name, "fields": Value::Object(fields.clone()),
            "home": home
        }));
        let mut out_fields = fields.clone();
        let original_key = field_str(&fields, "key_file");
        if truthy(&norm["valid"]) {
            out_fields.insert("key_file".into(), norm["key_file"].clone());
        }
        let key_file_out = out_fields
            .get("key_file")
            .cloned()
            .unwrap_or_else(|| json!(""));
        taken.insert(final_name.clone());
        prepared.push(json!({
            "profile": final_name, "original_profile": profile,
            "renamed": renamed, "fields": render_fields(&out_fields),
            "original_key_file": original_key, "key_file": key_file_out}));
    }
    json!({"ok": true, "prepared": prepared, "skipped": skipped,
           "error": "", "taken": taken.iter().collect::<Vec<_>>()})
}

fn commit_profiles(inp: &Value) -> Value {
    let profiles: Vec<Value> = match get(inp, "profiles") {
        Value::Array(a) => a.iter().filter(|p| p.is_object()).cloned().collect(),
        _ => Vec::new(),
    };
    let results_in = get(inp, "append_results").clone();
    let key_ready_raw = get(inp, "key_ready").clone();
    let mut results: Vec<Value> = Vec::new();
    let mut calls: Vec<String> = Vec::new();
    let mut error = Value::Null;
    let mut committed = 0u64;
    for (idx, item) in profiles.iter().enumerate() {
        let profile = s(get(item, "profile")).to_string();
        let fields: Map<String, Value> = match get(item, "fields") {
            Value::Object(o) => o.clone(),
            _ => Map::new(),
        };
        let mut key_file = s(get(item, "key_file")).to_string();
        if key_file.is_empty() {
            key_file = field_str(&fields, "key_file");
        }
        let mut original = s(get(item, "original_key_file")).to_string();
        if original.is_empty() {
            original = s(get(item, "original")).to_string();
        }
        let res: Option<Value> = match &results_in {
            Value::Object(o) => o.get(&profile).cloned(),
            Value::Array(a) => a.get(idx).cloned(),
            _ => None,
        };
        let (status, res_error): (String, Option<String>) = match &res {
            Some(Value::Object(_)) => {
                let r = res.as_ref().unwrap();
                let st = s(get(r, "status")).to_string();
                let st = if st.is_empty() {
                    if truthy(get(r, "written")) {
                        "written".into()
                    } else {
                        "exists".into()
                    }
                } else {
                    st
                };
                let e = get(r, "error");
                (st, if truthy(e) { Some(s(e).to_string()) } else { None })
            }
            Some(Value::String(t)) => (t.clone(), None),
            _ => ("written".into(), None),
        };
        if res_error.is_some() || status == "value_error" {
            error = json!(res_error
                .filter(|e| !e.is_empty())
                .unwrap_or_else(|| "append_profile 失败".into()));
            results.push(json!({"profile": profile, "status": "error",
                "written": false, "copied": false, "key_file": key_file}));
            calls.push(format!("append_profile:{profile}:error"));
            break;
        }
        let written = status == "written";
        let ready = match &key_ready_raw {
            Value::Object(o) => truthy(o.get(&profile).unwrap_or(&Value::Null)),
            Value::Null => true,
            v => truthy(v),
        };
        let copied = ready && !original.is_empty() && !key_file.is_empty()
            && original != key_file;
        if copied {
            calls.push(format!("maybe_copy:{original}->{key_file}"));
        }
        calls.push(format!("append_profile:{profile}:{status}"));
        if written {
            committed += 1;
        }
        results.push(json!({"profile": profile, "status": status,
            "written": written, "copied": copied, "key_file": key_file}));
    }
    json!({"ok": true, "results": results, "committed": committed,
           "error": error, "calls": calls})
}

fn add_compartments(inp: &Value) -> Value {
    let profiles: Vec<Value> = match get(inp, "profiles") {
        Value::Array(a) => a.iter().filter(|p| p.is_object()).cloned().collect(),
        _ => Vec::new(),
    };
    let env = get(inp, "env").clone();
    let env_path = {
        let p = s(get(inp, "env_path"));
        if p.is_empty() { ".env" } else { p }
    }
    .to_string();
    let (lines, exists): (Vec<String>, bool) = match get(inp, "existing") {
        Value::Array(a) => (a.iter().map(|v| s(v).to_string()).collect(), true),
        Value::String(t) => {
            (t.split('\n').map(|l| l.to_string()).collect(), true)
        }
        _ => (Vec::new(), truthy(get(inp, "env_exists"))),
    };
    let mut updates = Map::new();
    let mut skipped: Vec<Value> = Vec::new();
    for item in &profiles {
        let profile = s(get(item, "profile")).to_string();
        let fields: Map<String, Value> = match get(item, "fields") {
            Value::Object(o) => o.clone(),
            _ => Map::new(),
        };
        let mut tenancy = field_str(&fields, "tenancy");
        if tenancy.is_empty() {
            tenancy = s(get(item, "tenancy")).trim().to_string();
        }
        let var: String = "MBOT_COMPARTMENT_".to_string()
            + &profile
                .chars()
                .map(|c| {
                    if c.is_ascii_alphanumeric() {
                        c.to_ascii_uppercase()
                    } else {
                        '_'
                    }
                })
                .collect::<String>();
        let env_val = env.get(&var).cloned().unwrap_or(Value::Null);
        if env.get(&var).is_some() && !s(&env_val).trim().is_empty() {
            skipped.push(json!({"profile": profile, "var": var,
                                "reason": "env_present"}));
            continue;
        }
        if tenancy.is_empty() {
            skipped.push(json!({"profile": profile, "var": var,
                                "reason": "empty_tenancy"}));
            continue;
        }
        updates.insert(var, json!(tenancy));
    }
    if updates.is_empty() {
        return json!({"ok": true, "updates": {}, "env_path": env_path,
                      "lines": lines, "saved": false, "skipped": skipped,
                      "calls": []});
    }
    let mut out_lines: Vec<String> = Vec::new();
    if exists {
        for line in &lines {
            if updates.keys().any(|var| line.starts_with(&format!("{var}="))) {
                continue;
            }
            out_lines.push(line.clone());
        }
    }
    for (var, val) in &updates {
        out_lines.push(format!("{var}={}", s(val)));
    }
    let saved = err_stage(inp).as_deref() != Some("os");
    let calls = if saved {
        vec![format!("write_env:{env_path}")]
    } else {
        vec!["write_env_failed_swallowed".to_string()]
    };
    json!({"ok": true, "updates": Value::Object(updates),
           "env_path": env_path, "lines": out_lines, "saved": saved,
           "skipped": skipped, "calls": calls})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "free_profile_name" => free_profile_name(inp),
        "profile_exists" => profile_exists(inp),
        "is_default_target" => is_default_target(inp),
        "remove_profile" => remove_profile(inp),
        "has_section_ci" => has_section_ci(inp),
        "append_block" => append_block(inp),
        "append_block_locked" => append_block_locked(inp),
        "commit_cf" => commit_cf(inp),
        "append_profile" => append_profile(inp),
        "normalize_key_file" => normalize_key_file(inp),
        "valid_pem" => valid_pem(inp),
        "maybe_copy_key" => maybe_copy_key(inp),
        "prepare_profiles" => prepare_profiles(inp),
        "commit_profiles" => commit_profiles(inp),
        "add_compartments" => add_compartments(inp),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = std::io::stdin().take(1024 * 1024 + 1).read_to_string(&mut buf);
    let fail = |code: &str, msg: &str| -> ! {
        println!(
            "{}",
            json!({"ok": false, "error": {"code": code, "message": msg}})
        );
        std::process::exit(1);
    };
    if buf.len() > 1024 * 1024 {
        fail("bad_input", "input too large");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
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
    fn free_name_starts_at_two() {
        let r = free_profile_name(&json!({"base": "A", "taken": ["A_2"]}));
        assert_eq!(r["name"], json!("A_3"));
    }
    #[test]
    fn remove_keeps_other_sections() {
        let r = remove_profile(&json!({"profile": "OTHER",
            "lines": ["[DEFAULT]", "user=u1", "[OTHER]", "user=u2"]}));
        assert_eq!(r["output_lines"], json!(["[DEFAULT]", "user=u1"]));
    }
    #[test]
    fn cf_needs_token_or_key_email() {
        assert_eq!(
            commit_cf(&json!({"cloudflare": {"key_present": true}}))["status"],
            json!("empty")
        );
        assert_eq!(
            commit_cf(&json!({"cloudflare": {"token_present": true}}))["status"],
            json!("saved")
        );
    }
    #[test]
    fn normalize_outside_home_renames() {
        let r = normalize_key_file(&json!({"profile": "A",
            "fields": {"key_file": "/etc/key.pem"}}));
        assert_eq!(r["key_file"], json!("~/.oci/A.pem"));
    }
}
