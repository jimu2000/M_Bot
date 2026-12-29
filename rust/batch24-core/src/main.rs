//! batch24 pure logic: oci/iam_authz (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Value};
use std::io::Read;

const LABELS: [(&str, &str); 23] = [
    ("create_user", "新建普通用户"),
    ("create_admin", "新建高级管理员"),
    ("create_low_priv_user", "新建低权用户"),
    ("create_bot_user", "新建 Bot API 用户"),
    ("update_user", "修改用户（描述/邮箱）"),
    ("delete_user", "删除用户"),
    ("reset_password", "重置控制台密码"),
    ("create_api_key", "新增 API Key"),
    ("upload_api_key", "上传 API Key"),
    ("delete_api_key", "删除 API Key"),
    ("create_smtp_credential", "新建 SMTP 凭据"),
    ("delete_mfa", "删除 MFA 设备"),
    ("add_to_group", "把用户加进组"),
    ("remove_from_group", "把用户移出组"),
    ("delete_policy", "删除 IAM Policy"),
    ("delete_group", "删除 IAM 组"),
    ("manage_policy", "管理 IAM Policy"),
    ("list_users", "列出 IAM 用户"),
    ("view_user", "查看用户详情"),
    ("list_api_keys", "列出 API Key"),
    ("read_billing", "读取账单/用量"),
    ("manage_protected_list", "管理受保护名单"),
    ("manage_roles", "管理 IAM 角色"),
];
const IAM_ADMIN: [&str; 15] = [
    "create_user", "update_user", "delete_user", "reset_password",
    "create_api_key", "upload_api_key", "delete_api_key",
    "create_smtp_credential", "delete_mfa", "add_to_group",
    "remove_from_group", "list_users", "view_user", "list_api_keys",
    "read_billing",
];
const READONLY: [&str; 4] = ["list_users", "view_user", "list_api_keys", "read_billing"];
const READ_ACTIONS: [&str; 3] = ["list_users", "view_user", "list_api_keys"];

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

/// Python str() approximation for JSON scalars (message interpolation).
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

fn label_of(action: &str) -> Option<&'static str> {
    LABELS.iter().find(|(k, _)| *k == action).map(|(_, v)| *v)
}

fn action_label(action: &Value) -> Value {
    match action.as_str().and_then(label_of) {
        Some(l) => json!(l),
        None => action.clone(),
    }
}

fn role_allowed(role: &Value, action: &Value) -> bool {
    let a = action.as_str().unwrap_or("");
    match role.as_str() {
        Some("super_admin") => label_of(a).is_some(),
        Some("iam_admin") => IAM_ADMIN.contains(&a),
        Some("readonly") => READONLY.contains(&a),
        _ => false,
    }
}

fn authorize(role: &Value, action: &Value, target: &Value,
             protected: &Value, group_name: &Value, is_admin: &Value) -> Value {
    let a = action.as_str().unwrap_or("");
    let Some(label) = label_of(a) else {
        return json!([false, format!("未知 IAM 动作：{}，已拒绝", py_str(action))]);
    };
    // Original: non-string target is never protected
    // (is_protected_admin); short OCID tail is ???? when len <= 4.
    if let Some(t_raw) = target.as_str() {
        let t = t_raw.trim();
        let hit = !t.is_empty() && protected.as_array().map_or(false, |arr| {
            arr.iter().any(|x| x.as_str() == Some(t))
        });
        if hit {
            if READ_ACTIONS.contains(&a) && role.as_str() == Some("super_admin") {
                return json!([true, role]);
            }
            let tail: String = if t.chars().count() > 4 {
                t.chars().rev().take(4).collect::<Vec<_>>()
                    .into_iter().rev().collect()
            } else { "????".into() };
            return json!([false, format!(
                "受保护的高级管理员账号（…{}）不能在 M_Bot 里{}；请在 OCI 控制台操作，或先由高级管理员把它移出受保护名单。",
                tail, label)]);
        }
    }
    if (a == "add_to_group" || a == "remove_from_group")
        && (truthy(is_admin)
            || group_name.as_str().map_or(false,
                |g| g.trim() == "Administrators"))
        && role.as_str() != Some("super_admin")
    {
        return json!([false,
            "只有超级管理员可以把用户加进 / 移出 Administrators 组；低权账号不能通过改组自我提权或破坏管理面。"]);
    }
    if role_allowed(role, action) {
        json!([true, role])
    } else {
        json!([false, format!(
            "角色“{}”无权{}；请用超级管理员账号操作，或请超级管理员在角色表里调整你的权限。",
            py_str(role), label)])
    }
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let get = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    match op {
        "action_label" => Some(action_label(&get("action"))),
        "role_allowed" => Some(json!(role_allowed(&get("role"), &get("action")))),
        "authorize" => Some(authorize(&get("role"), &get("action"), &get("target"),
                                      &get("protected"), &get("group_name"),
                                      &get("is_admin_group"))),
        "billing_allowed" => Some(authorize(&get("role"), &json!("read_billing"),
                                            &Value::Null, &json!([]),
                                            &Value::Null, &json!(false))),
        _ => None,
    }
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (ok, body, code, op_echo) = match parsed {
        Err(_) => (false, json!({"code": "bad_json"}), 1, String::new()),
        Ok(v) => {
            if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (false, json!({"code": "bad_schema_version"}), 1, String::new())
            } else {
                let op = v.get("op").and_then(|x| x.as_str()).unwrap_or("");
                let inp = v.get("input").cloned().unwrap_or(Value::Null);
                if !inp.is_object() && !inp.is_null() {
                    (false, json!({"code": "bad_input"}), 1, op.to_string())
                } else {
                    match dispatch(op, &inp) {
                        Some(result) => (true, result, 0, op.to_string()),
                        None => (false, json!({"code": "unknown_op"}), 1, op.to_string()),
                    }
                }
            }
        }
    };
    if ok {
        println!("{}", json!({"schema_version": 1, "op": op_echo, "ok": true, "result": body}));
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
        assert_eq!(action_label(&json!("create_admin")), json!("新建高级管理员"));
        assert_eq!(action_label(&json!("nope")), json!("nope"));
        assert_eq!(LABELS.len(), 23);
    }
    #[test]
    fn role_matrix() {
        assert!(role_allowed(&json!("super_admin"), &json!("manage_roles")));
        assert!(!role_allowed(&json!("super_admin"), &json!("nope")));
        assert!(!role_allowed(&json!("iam_admin"), &json!("create_admin")));
        assert!(role_allowed(&json!("readonly"), &json!("read_billing")));
        assert!(!role_allowed(&json!("bot_api"), &json!("list_users")));
    }
    #[test]
    fn protected_target() {
        let p = json!(["ocid1.user.oc1..fakeadmin1"]);
        let r = authorize(&json!("super_admin"), &json!("delete_user"),
                          &json!("ocid1.user.oc1..fakeadmin1"), &p,
                          &Value::Null, &json!(false));
        assert_eq!(r[0], json!(false));
        let r = authorize(&json!("super_admin"), &json!("view_user"),
                          &json!("ocid1.user.oc1..fakeadmin1"), &p,
                          &Value::Null, &json!(false));
        assert_eq!(r, json!([true, "super_admin"]));
    }
    #[test]
    fn admin_group_guard() {
        let r = authorize(&json!("iam_admin"), &json!("add_to_group"),
                          &Value::Null, &json!([]),
                          &json!("Administrators"), &json!(false));
        assert_eq!(r[0], json!(false));
    }
}
