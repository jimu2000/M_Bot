//! batch25 pure logic: oci/iam_auth (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::io::Read;

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map_or(false, |x| x != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// Python str() approximation for JSON scalars.
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 { format!("{:.1}", f) }
                else { format!("{}", f) }
            }
        }
        other => other.to_string(),
    }
}

fn groups_of(v: &Value) -> Vec<String> {
    let mut set = BTreeSet::new();
    if let Some(arr) = v.as_array() {
        for g in arr {
            if let Some(s) = g.as_str() {
                set.insert(s.to_string());
            }
        }
    }
    set.into_iter().collect()
}

#[allow(clippy::too_many_arguments)]
fn capability_dict(caller: &Value, role: &Value, is_admin: bool,
                   can_manage: bool, can_list: bool, can_billing: bool,
                   known: bool, source: &Value, groups: Vec<String>) -> Value {
    let suffix = if truthy(caller) {
        let s = py_str(caller);
        let chars: Vec<char> = s.chars().collect();
        if chars.len() > 4 {
            chars[chars.len() - 4..].iter().collect::<String>()
        } else {
            "????".into()
        }
    } else {
        String::new()
    };
    let mut m = Map::new();
    m.insert("caller_ocid_suffix".into(), json!(suffix));
    m.insert("role".into(), role.clone());
    m.insert("is_admin_profile".into(), json!(is_admin));
    m.insert("can_manage_users".into(), json!(can_manage));
    m.insert("can_manage_admins".into(), json!(is_admin));
    m.insert("can_list_users".into(), json!(can_list));
    m.insert("can_read_billing".into(), json!(can_billing));
    m.insert("capability_known".into(), json!(known));
    m.insert("source".into(), source.clone());
    m.insert("groups".into(), json!(groups));
    Value::Object(m)
}

#[allow(clippy::too_many_arguments)]
fn detect(actor: &Value, role: &Value, protected: &Value,
          list_corrupt: &Value, bootstrap: &Value, has_cli: &Value,
          tenancy: &Value, can_list: &Value, groups: &Value) -> Value {
    let actor_s: Option<String> = actor.as_str()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty());
    let caller = match &actor_s {
        Some(s) => json!(s),
        None => Value::Null,
    };
    let low = |source: &str| capability_dict(
        &caller, role, false, false, false, false, false,
        &json!(source), vec![]);
    let full = |source: &str| capability_dict(
        &caller, role, true, true, true, true, true,
        &json!(source), vec![]);
    let Some(actor) = actor_s else { return low("unknown") };
    if truthy(list_corrupt) {
        return low("protected_list_unavailable");
    }
    let prot: Vec<&str> = protected.as_array()
        .map(|a| a.iter().filter_map(|x| x.as_str()).collect())
        .unwrap_or_default();
    if prot.is_empty() {
        return if truthy(bootstrap) {
            full("bootstrap")
        } else {
            low("protected_list_unavailable")
        };
    }
    if prot.contains(&actor.as_str()) {
        return full("protected_list");
    }
    if !truthy(has_cli) || !truthy(tenancy) {
        return low("unknown");
    }
    let gs = groups_of(groups);
    let is_admin = gs.iter().any(|g| g == "Administrators");
    capability_dict(
        &caller, role, is_admin,
        is_admin || gs.iter().any(|g| g == "MBOT_User_Managers"),
        truthy(can_list),
        is_admin || gs.iter().any(|g| g == "MBOT_Billing_Readers"),
        true,
        &json!(if is_admin { "admin_group" } else { "probes" }),
        gs)
}

fn require(cap: &Value, field: &str, msg: &str) -> Value {
    let ok = cap.as_object()
        .and_then(|o| o.get(field))
        .map_or(false, truthy);
    if ok { json!([true, ""]) } else { json!([false, msg]) }
}

fn is_authz_failure(text: &Value) -> bool {
    if !truthy(text) {
        return false;
    }
    let s = py_str(text).to_lowercase();
    ["notauthorizedornotfound", "not authorized",
     "authorization failed", "not authorised"]
        .iter().any(|m| s.contains(m))
}

/// Manual INI parse approximating configparser (interpolation off);
/// DEFAULT is an ordinary section. Mirrors batch25_pure_spec.py.
fn config_user(profile: &Value, text: &Value) -> Value {
    if !truthy(profile) {
        return Value::Null;
    }
    let Some(text) = text.as_str() else { return Value::Null };
    let profile = py_str(profile);
    let mut sections: Vec<(String, Vec<(String, String)>)> = Vec::new();
    let mut current: Option<usize> = None;
    for raw in text.lines() {
        let line = raw.trim();
        if line.is_empty() || line.starts_with(';') || line.starts_with('#') {
            continue;
        }
        if line.starts_with('[') {
            if !line.ends_with(']') || line.chars().count() < 3 {
                return Value::Null;
            }
            let name = line[1..line.len() - 1].trim().to_string();
            if name.is_empty() || sections.iter().any(|(n, _)| *n == name) {
                return Value::Null;
            }
            sections.push((name, Vec::new()));
            current = Some(sections.len() - 1);
            continue;
        }
        let Some(ci) = current else { return Value::Null };
        let idx = [line.find('='), line.find(':')]
            .into_iter().flatten().min();
        let Some(i) = idx else { return Value::Null };
        let key = line[..i].trim().to_lowercase();
        if key.is_empty()
            || sections[ci].1.iter().any(|(k, _)| *k == key)
        {
            return Value::Null;
        }
        let value = line[i + 1..].trim().to_string();
        sections[ci].1.push((key, value));
    }
    for (name, entries) in &sections {
        if *name == profile {
            for (k, v) in entries {
                if k == "user" {
                    return if v.is_empty() {
                        Value::Null
                    } else {
                        json!(v)
                    };
                }
            }
        }
    }
    Value::Null
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let get = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    match op {
        "capability_dict" => Some(capability_dict(
            &get("caller"), &get("role"), truthy(&get("is_admin")),
            truthy(&get("can_manage")), truthy(&get("can_list")),
            truthy(&get("can_billing")), truthy(&get("known")),
            &get("source"), groups_of(&get("groups")))),
        "detect_capability" => Some(detect(
            &get("actor"), &get("role"), &get("protected"),
            &get("list_corrupt"), &get("bootstrap"), &get("has_cli"),
            &get("tenancy"), &get("can_list"), &get("groups"))),
        "require_admin" => Some(require(&get("cap"), "is_admin_profile",
            "当前 Oracle 账号权限不足：该操作需要管理员 profile（Administrators 组成员，或受保护的高级管理员账号），当前账号为低权账号。请切换到管理员账号的 profile 后再试，或请高级管理员操作。")),
        "require_manage_users" => Some(require(&get("cap"), "can_manage_users",
            "当前 Oracle 账号权限不足：该操作需要有管理 IAM 用户权限的账号（Administrators 组，或 MBOT_User_Managers 组成员），当前账号没有管理用户的权限。请切换到有权限的账号的 profile 后再试，或请高级管理员操作。")),
        "is_authz_failure" => Some(json!(is_authz_failure(&get("text")))),
        "config_user" => Some(config_user(&get("profile"), &get("text"))),
        _ => None,
    }
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (ok, body, code) = match parsed {
        Err(_) => (false, json!({"code": "bad_json"}), 1),
        Ok(v) => {
            if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (false, json!({"code": "bad_schema_version"}), 1)
            } else {
                let op = v.get("op").and_then(|x| x.as_str()).unwrap_or("");
                let inp = v.get("input").cloned().unwrap_or(Value::Null);
                if !inp.is_object() && !inp.is_null() {
                    (false, json!({"code": "bad_input"}), 1)
                } else {
                    match dispatch(op, &inp) {
                        Some(result) => (true, result, 0),
                        None => (false, json!({"code": "unknown_op"}), 1),
                    }
                }
            }
        }
    };
    if ok {
        println!("{}", json!({"schema_version": 1, "ok": true, "result": body}));
    } else {
        println!("{}", json!({"schema_version": 1, "ok": false, "error": body}));
    }
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn suffix() {
        let c = capability_dict(&json!("ocid1.user.oc1..fakeadmin1"),
            &json!("super_admin"), true, true, true, true, true,
            &json!("protected_list"), vec!["Administrators".into()]);
        assert_eq!(c["caller_ocid_suffix"], json!("min1"));
        assert_eq!(c["can_manage_admins"], json!(true));
        let c = capability_dict(&Value::Null, &Value::Null, false, false,
            false, false, false, &json!("unknown"), vec![]);
        assert_eq!(c["caller_ocid_suffix"], json!(""));
    }
    #[test]
    fn detect_branches() {
        let p = json!(["ocid1.user.oc1..fakeadmin1"]);
        let r = detect(&json!("ocid1.user.oc1..fakeadmin1"),
            &json!("super_admin"), &p, &json!(false), &json!(false),
            &json!(true), &json!("t"), &json!(true), &json!([]));
        assert_eq!(r["source"], json!("protected_list"));
        assert_eq!(r["is_admin_profile"], json!(true));
        let r = detect(&json!("ocid1.user.oc1..fakeuser22"),
            &json!("readonly"), &p, &json!(false), &json!(false),
            &json!(true), &json!("t"), &json!(true),
            &json!(["MBOT_User_Managers"]));
        assert_eq!(r["source"], json!("probes"));
        assert_eq!(r["can_manage_users"], json!(true));
        assert_eq!(r["is_admin_profile"], json!(false));
    }
    #[test]
    fn require_and_authz() {
        assert_eq!(require(&json!({"is_admin_profile": true}),
            "is_admin_profile", "x"), json!([true, ""]));
        assert_eq!(require(&Value::Null, "is_admin_profile", "x")[0],
            json!(false));
        assert!(is_authz_failure(&json!("NotAuthorizedOrNotFound")));
        assert!(!is_authz_failure(&json!("boom")));
    }
    #[test]
    fn ini() {
        let text = "[DEFAULT]\nuser = ocid1.user.oc1..d1\n[P]\nUSER: ocid1.user.oc1..p1\n";
        assert_eq!(config_user(&json!("P"), &json!(text)),
            json!("ocid1.user.oc1..p1"));
        assert_eq!(config_user(&json!("Q"), &json!(text)), Value::Null);
        assert_eq!(config_user(&json!("P"),
            &json!("[P]\nuser = a\n[P]\nuser = b\n")), Value::Null);
    }
}
