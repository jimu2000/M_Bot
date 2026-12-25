//! batch23 pure logic: oci/iam_roles (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const ROLES: [&str; 4] = ["super_admin", "iam_admin", "readonly", "bot_api"];
const CORRUPT_MSG: &str = "IAM 角色表文件已损坏，拒绝写入新角色（直接改写会把全表登记清空）；请检查服务端角色表文件、修复或恢复备份后再重试。";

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

/// Python str() approximation for JSON scalars (error message interpolation).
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

fn valid_role(v: &Value) -> bool {
    v.as_str().map_or(false, |r| ROLES.contains(&r))
}

fn unknown_msg(role: &Value) -> String {
    format!("未知角色：{}（只允许 super_admin, iam_admin, readonly, bot_api）",
            py_str(role))
}

fn role_label(role: &Value) -> Value {
    match role.as_str() {
        Some("super_admin") => json!("超级管理员"),
        Some("iam_admin") => json!("IAM 低权限管理员"),
        Some("readonly") => json!("只读用户"),
        Some("bot_api") => json!("Bot API 用户"),
        _ => role.clone(),
    }
}

fn parse_roles(inp: &Value) -> Value {
    if truthy(&inp.get("file_missing").cloned().unwrap_or(Value::Null)) {
        return json!([{}, "missing"]);
    }
    let data = inp.get("data").cloned().unwrap_or(Value::Null);
    let Some(roles) = data.get("roles").and_then(|r| r.as_object()) else {
        return json!([{}, "corrupt"]);
    };
    let mut out = Map::new();
    for (ocid, role) in roles {
        if ocid.starts_with("ocid1.user.") && valid_role(role) {
            out.insert(ocid.trim().to_string(), role.clone());
        }
    }
    json!([Value::Object(out), "present"])
}

/// Returns Ok(cleaned) or Err(message). Non-object roles treated as empty
/// (Python spec: `roles or {}`; truthy non-dict would raise there).
fn clean_roles(roles: &Value) -> Result<Map<String, Value>, String> {
    let mut out = Map::new();
    let Some(obj) = roles.as_object() else { return Ok(out) };
    for (ocid, role) in obj {
        if !ocid.starts_with("ocid1.user.") {
            return Err("角色表只接受 OCI 用户 OCID（ocid1.user.… 形态）".into());
        }
        if !valid_role(role) {
            return Err(unknown_msg(role));
        }
        out.insert(ocid.trim().to_string(), role.clone());
    }
    Ok(out)
}

fn clean_result(roles: &Value) -> Value {
    match clean_roles(roles) {
        Ok(m) => json!([true, Value::Object(m)]),
        Err(e) => json!([false, e]),
    }
}

fn roles_payload(inp: &Value) -> Value {
    let roles = inp.get("roles").cloned().unwrap_or(Value::Null);
    match clean_roles(&roles) {
        Err(e) => json!([false, e]),
        Ok(m) => {
            let mut keys: Vec<&String> = m.keys().collect();
            keys.sort();
            let mut sorted = Map::new();
            for k in keys {
                sorted.insert(k.clone(), m[k].clone());
            }
            json!([true, {"version": 1, "roles": Value::Object(sorted)}])
        }
    }
}

fn set_role(inp: &Value) -> Value {
    let ocid = inp.get("ocid").cloned().unwrap_or(Value::Null);
    let role = inp.get("role").cloned().unwrap_or(Value::Null);
    let Some(ocid_s) = ocid.as_str().filter(|s| s.starts_with("ocid1.user."))
    else {
        return json!([false, "只接受 OCI 用户 OCID（ocid1.user.… 形态）"]);
    };
    if !valid_role(&role) {
        return json!([false, unknown_msg(&role)]);
    }
    if inp.get("status").and_then(|s| s.as_str()) == Some("corrupt") {
        return json!([false, CORRUPT_MSG]);
    }
    let mut new = inp.get("roles").and_then(|r| r.as_object())
        .cloned().unwrap_or_default();
    new.insert(ocid_s.trim().to_string(), role);
    clean_result(&Value::Object(new))
}

fn remove_role(inp: &Value) -> Value {
    if inp.get("status").and_then(|s| s.as_str()) == Some("corrupt") {
        return json!([false, CORRUPT_MSG]);
    }
    let mut new = inp.get("roles").and_then(|r| r.as_object())
        .cloned().unwrap_or_default();
    let key = inp.get("ocid").and_then(|o| o.as_str())
        .map(|s| s.trim()).unwrap_or("");
    new.shift_remove(key);
    clean_result(&Value::Object(new))
}

fn resolve_actor_role(inp: &Value) -> Value {
    let get = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    let protected = get("protected");
    let roles = get("roles");
    // Original semantics (oci/iam_roles.py): protected=null means the
    // protected list is missing/empty on disk; unless corrupt, bootstrap
    // decides immediately (on -> super_admin, off -> readonly
    // fail-closed) WITHOUT consulting the roles table.
    if let Some(list) = protected.as_array() {
        if list.is_empty() {
            return json!(if truthy(&get("allow_empty")) {
                "super_admin" } else { "readonly" });
        }
    }
    if protected.is_null() {
        if inp.get("status").and_then(|s| s.as_str()) == Some("corrupt") {
            return json!("readonly");
        }
        return json!(if truthy(&get("bootstrap")) {
            "super_admin" } else { "readonly" });
    }
    let actor_key = get("actor").as_str()
        .map(|s| s.trim().to_string()).unwrap_or_default();
    if !actor_key.is_empty() {
        if let Some(list) = protected.as_array() {
            if list.iter().any(|p| p.as_str() == Some(actor_key.as_str())) {
                return json!("super_admin");
            }
        }
        if let Some(role) = roles.get(&actor_key) {
            if valid_role(role) {
                return role.clone();
            }
        }
    }
    json!("readonly")
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let get = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    Some(match op {
        "role_label" => role_label(&get("role")),
        "parse_roles" => parse_roles(inp),
        "clean_roles" => clean_result(&get("roles")),
        "roles_payload" => roles_payload(inp),
        "set_role" => set_role(inp),
        "remove_role" => remove_role(inp),
        "resolve_actor_role" => resolve_actor_role(inp),
        _ => return None,
    })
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
    fn labels() {
        assert_eq!(role_label(&json!("super_admin")), json!("超级管理员"));
        assert_eq!(role_label(&json!("nope")), json!("nope"));
        assert_eq!(role_label(&json!(null)), json!(null));
        assert_eq!(role_label(&json!(0)), json!(0));
        assert_eq!(role_label(&json!(false)), json!(false));
    }
    #[test]
    fn parse_filters_invalid() {
        let inp = json!({"data": {"roles": {
            "ocid1.user.oc1..aaaa": "readonly", "bad": "readonly",
            "ocid1.user.oc1..bbbb": "nope"}}, "file_missing": false});
        let r = parse_roles(&inp);
        assert_eq!(r[1], json!("present"));
        assert_eq!(r[0].as_object().unwrap().len(), 1);
    }
    #[test]
    fn set_corrupt_refused() {
        let inp = json!({"roles": {}, "status": "corrupt",
                         "ocid": "ocid1.user.oc1..aaaa", "role": "readonly"});
        assert_eq!(set_role(&inp)[0], json!(false));
    }
    #[test]
    fn resolve_protected_super() {
        let inp = json!({"actor": "ocid1.user.oc1..aaaa",
                         "protected": ["ocid1.user.oc1..aaaa"],
                         "status": "present", "bootstrap": false,
                         "allow_empty": false,
                         "roles": {"ocid1.user.oc1..aaaa": "readonly"}});
        assert_eq!(resolve_actor_role(&inp), json!("super_admin"));
    }
    #[test]
    fn resolve_bootstrap_immediate_no_table() {
        // protected=null, bootstrap on: super_admin even if table says readonly.
        let inp = json!({"actor": "ocid1.user.oc1..aaaa",
                         "protected": null, "status": "missing",
                         "bootstrap": true, "allow_empty": false,
                         "roles": {"ocid1.user.oc1..aaaa": "readonly"}});
        assert_eq!(resolve_actor_role(&inp), json!("super_admin"));
        // bootstrap off: readonly fail-closed even if table grants iam_admin.
        let inp = json!({"actor": "ocid1.user.oc1..aaaa",
                         "protected": null, "status": "missing",
                         "bootstrap": false, "allow_empty": false,
                         "roles": {"ocid1.user.oc1..aaaa": "iam_admin"}});
        assert_eq!(resolve_actor_role(&inp), json!("readonly"));
    }
}
