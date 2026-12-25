//! batch39 pure logic: oci/iam (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Value};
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
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|m| m.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}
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
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, x)| format!("{}: {}",
                py_repr(&Value::String(k.clone())), py_repr(x)))
             .collect::<Vec<_>>().join(", ")),
    }
}
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => {
            let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
            let mut out = String::new();
            out.push(quote);
            for c in s.chars() {
                match c {
                    '\\' => out.push_str("\\\\"),
                    '\n' => out.push_str("\\n"),
                    '\r' => out.push_str("\\r"),
                    '\t' => out.push_str("\\t"),
                    c if c == quote => { out.push('\\'); out.push(c); }
                    c if (c as u32) < 0x20 || (c as u32) == 0x7f =>
                        out.push_str(&format!("\\x{:02x}", c as u32)),
                    c => out.push(c),
                }
            }
            out.push(quote);
            out
        }
        other => py_str(other),
    }
}
fn strip(s: &str) -> &str { s.trim() }

fn extract_data(result: &Value) -> Value {
    if let Some(d) = get(result, "data") { return d.clone(); }
    result.clone()
}
fn extract_list(result: &Value) -> Value {
    if result.is_object() {
        let d = field(result, "data");
        return if d.is_array() { d } else { json!([]) };
    }
    if result.is_array() { return result.clone(); }
    json!([])
}
fn create_user_args(inp: &Value) -> Value {
    let compartment = field(inp, "compartment");
    let name = field(inp, "name");
    let email = field(inp, "email");
    let description = field(inp, "description");
    let mut args = vec!["iam".to_string(), "user".into(), "create".into(),
        "--compartment-id".into(), py_str(&compartment),
        "--name".into(), py_str(&name)];
    if truthy(&email) {
        args.push("--email".into());
        args.push(py_str(&email));
    }
    let mut safe = if description.is_null() { String::new() }
        else { strip(&py_str(&description)).to_string() };
    if safe.is_empty() {
        safe = format!("Managed by M_Bot: {}", py_str(&name))
            .chars().take(400).collect();
    }
    if safe.chars().count() > 400 {
        return json!([false, "用户描述不能超过 400 个字符"]);
    }
    for a in ["--description", &safe, "--wait-for-state", "ACTIVE",
              "--wait-interval-seconds", "2", "--max-wait-seconds", "60"] {
        args.push(a.to_string());
    }
    json!([true, args])
}
fn group_id(groups: &Value, name: &Value) -> Value {
    if let Some(arr) = groups.as_array() {
        for g in arr {
            if get(g, "name") == Some(name) {
                return field(g, "id");
            }
        }
    }
    Value::Null
}
fn build_config(inp: &Value) -> Value {
    let profile = field(inp, "profile");
    let user = field(inp, "user");
    let fingerprint = field(inp, "fingerprint");
    let tenancy = field(inp, "tenancy");
    let region = field(inp, "region");
    if !(truthy(&profile) && truthy(&user) && truthy(&fingerprint)
         && truthy(&tenancy)) {
        return json!([false, "生成 OCI 配置缺少必要字段"]);
    }
    let region_s = if truthy(&region) { py_str(&region) }
        else { "ap-singapore-1".into() };
    json!([true, format!("[{}]\nuser={}\nfingerprint={}\nkey_file=/root/oci_api_key.pem\ntenancy={}\nregion={}\n",
        py_str(&profile), py_str(&user), py_str(&fingerprint),
        py_str(&tenancy), region_s)])
}
fn normalize_statement(text: &Value) -> String {
    let s = match text {
        Value::String(s) => s.clone(),
        other => py_str(other),
    };
    let lower = s.to_lowercase();
    let mut out = String::new();
    let mut in_ws = false;
    for c in lower.chars() {
        if c.is_whitespace() {
            if !in_ws { out.push(' '); }
            in_ws = true;
        } else {
            out.push(c);
            in_ws = false;
        }
    }
    out
}
fn group_name(group: &Value) -> Result<String, Value> {
    match group.as_str() {
        Some(s) if !strip(s).is_empty() => Ok(strip(s).to_string()),
        _ => Err(json!([false, "group_name 不能为空"])),
    }
}
fn billing_statements(group: &Value) -> Value {
    let g = match group_name(group) { Ok(g) => g, Err(e) => return e };
    if g.to_lowercase() == "administrators" {
        return json!([false, "账单只读组不能是 Administrators 组"]);
    }
    json!([true, [format!("Allow group {} to read usage-report in tenancy", g),
                  format!("Allow group {} to inspect invoices in tenancy", g)]])
}
fn user_manager_statements(group: &Value) -> Value {
    let g = match group_name(group) { Ok(g) => g, Err(e) => return e };
    if g.to_lowercase() == "administrators" {
        return json!([false, "用户管理组不能是 Administrators 组"]);
    }
    json!([true, [format!("Allow group {} to manage users in tenancy", g)]])
}
const FORBIDDEN: &[&str] = &[
    "manage all-resources", "manage policies", "manage groups",
    "manage dynamic-groups", "manage compartments",
    "manage identity-providers", "manage identity providers",
    "manage api-keys", "manage api keys",
    "manage auth-tokens", "manage auth tokens",
    "manage customer-secret-keys", "manage customer secret keys",
    "Administrators",
];
fn check_forbidden(inp: &Value) -> Value {
    let mut fragments: Vec<String> =
        FORBIDDEN.iter().map(|s| s.to_string()).collect();
    if let Some(extra) = field(inp, "extra").as_array() {
        for f in extra {
            if let Some(s) = f.as_str() { fragments.push(s.to_string()); }
        }
    }
    let context = field(inp, "context");
    if let Some(stmts) = field(inp, "statements").as_array() {
        for st in stmts {
            if !st.is_string() { continue; }
            let norm = normalize_statement(st);
            for frag in &fragments {
                if norm.contains(&frag.to_lowercase()) {
                    return json!([false, format!(
                        "{} 不允许包含提权语句：{}", py_str(&context), frag)]);
                }
            }
        }
    }
    json!([true, "ok"])
}
fn word_boundary_after(s: &str, end: usize) -> bool {
    // \b after a word char: next char absent or non-word.
    match s[end..].chars().next() {
        None => true,
        Some(c) => !(c.is_alphanumeric() || c == '_'),
    }
}
fn filter_old_statements(inp: &Value) -> Value {
    let expected: Vec<String> = match field(inp, "expected").as_array() {
        Some(a) => a.iter().filter_map(|x| x.as_str().map(String::from)).collect(),
        None => Vec::new(),
    };
    let mut out = Vec::new();
    if let Some(old) = field(inp, "old").as_array() {
        for item in old {
            let Some(s) = item.as_str() else { continue };
            let norm = strip(&normalize_statement(item)).to_string();
            let toks: Vec<&str> = norm.split(' ').collect();
            let read_like = toks.len() >= 5 && toks[0] == "allow"
                && toks[1] == "group" && !toks[2].is_empty() && toks[3] == "to"
                && ((toks[4].starts_with("read")
                        && word_boundary_after(toks[4], 4))
                    || (toks[4].starts_with("inspect")
                        && word_boundary_after(toks[4], 7)));
            let budget_like = toks.len() >= 6 && toks[0] == "allow"
                && toks[1] == "group" && !toks[2].is_empty() && toks[3] == "to"
                && toks[4] == "manage"
                && toks[5].starts_with("usage-budgets")
                && word_boundary_after(toks[5], "usage-budgets".len());
            if expected.contains(&norm) || read_like || budget_like {
                out.push(Value::String(s.to_string()));
            }
        }
    }
    Value::Array(out)
}
fn iam_constants() -> Value {
    json!({"max_description": 255, "admin_group": "Administrators",
           "billing_group": "MBOT_Billing_Readers",
           "user_manager_group": "MBOT_User_Managers",
           "billing_policy": "MBOT_Billing_Read_Policy",
           "user_manager_policy": "MBOT_User_Manager_Policy"})
}
fn last_admin_decision(inp: &Value) -> Value {
    let user = field(inp, "user");
    match user.as_str() {
        Some(s) if !s.is_empty() => {}
        _ => return json!([false, "user_id 不能为空"]),
    }
    let gid = group_id(&field(inp, "groups"), &json!("Administrators"));
    if !truthy(&gid) {
        return json!([false, "无法确认目标用户是否为最后一名管理员：租户下找不到 Administrators 组，已拒绝删除；请在 OCI 控制台核查组是否存在后再操作。"]);
    }
    let members = field(inp, "members");
    let Some(arr) = members.as_array() else {
        return json!([false, "无法确认目标用户是否为最后一名管理员：Administrators 组成员返回格式异常，已拒绝删除。"]);
    };
    let mut ids = Vec::new();
    for m in arr {
        let uid = field(m, "user-id");
        if !m.is_object() || !truthy(&uid) {
            return json!([false, "无法确认目标用户是否为最后一名管理员：Administrators 组成员信息不全（有成员缺 user-id），已拒绝删除。"]);
        }
        ids.push(uid);
    }
    if ids.len() == 1 && ids[0] == user {
        return json!([true, null]);
    }
    json!([false, null])
}
fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "extract_data" => extract_data(&field(inp, "result")),
        "extract_list" => extract_list(&field(inp, "result")),
        "create_user_args" => create_user_args(inp),
        "group_id" => group_id(&field(inp, "groups"), &field(inp, "name")),
        "build_config" => build_config(inp),
        "normalize_statement" =>
            Value::String(normalize_statement(&field(inp, "text"))),
        "billing_statements" => billing_statements(&field(inp, "group")),
        "user_manager_statements" =>
            user_manager_statements(&field(inp, "group")),
        "check_forbidden" => check_forbidden(inp),
        "filter_old_statements" => filter_old_statements(inp),
        "iam_constants" => iam_constants(),
        "last_admin_decision" => last_admin_decision(inp),
        _ => return None,
    })
}
fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if get(&v, "schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = get(&v, "op").and_then(|x| x.as_str()).unwrap_or("");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match dispatch(op, &input) {
                        Some(r) => (0, json!({"ok": true, "result": r})),
                        None => (1, json!({"ok": false,
                                           "error": {"code": "unknown_op"}})),
                    }
                }
            }
        }
    };
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extract_and_group() {
        assert_eq!(extract_data(&json!({"data": [1]})), json!([1]));
        assert_eq!(extract_data(&json!({"x": 1})), json!({"x": 1}));
        assert_eq!(extract_list(&json!({"data": "x"})), json!([]));
        assert_eq!(extract_list(&json!([1, 2])), json!([1, 2]));
        assert_eq!(group_id(&json!([{"name": "A", "id": "g1"}]),
                            &json!("A")), json!("g1"));
        assert_eq!(group_id(&json!([]), &json!("A")), Value::Null);
    }

    #[test]
    fn create_and_config() {
        let r = create_user_args(&json!({"compartment": "comp-1",
            "name": "api_user", "email": "a@example.com",
            "description": null}));
        assert_eq!(r[0], json!(true));
        assert!(r[1].as_array().unwrap().iter()
            .any(|a| a == "Managed by M_Bot: api_user"));
        assert_eq!(create_user_args(&json!({"compartment": "c",
            "name": "n", "description": "x".repeat(401)}))[0], json!(false));
        assert_eq!(build_config(&json!({"profile": "DEFAULT",
            "user": "ocid1.user.fake", "fingerprint": "aa:bb",
            "tenancy": "ocid1.tenancy.fake"}))[0], json!(true));
        assert_eq!(build_config(&json!({"profile": ""}))[0], json!(false));
    }

    #[test]
    fn statements_and_forbidden() {
        assert_eq!(normalize_statement(&json!("  Allow   GROUP  X ")),
                   " allow group x ");
        assert_eq!(billing_statements(&json!("Administrators"))[0],
                   json!(false));
        assert_eq!(billing_statements(&json!(" MBOT_Billing_Readers "))[0],
                   json!(true));
        assert_eq!(user_manager_statements(&json!(""))[0], json!(false));
        assert_eq!(check_forbidden(&json!({"statements":
            ["Allow group X to manage groups in tenancy"],
            "context": "billing", "extra": []}))[0], json!(false));
        assert_eq!(check_forbidden(&json!({"statements":
            ["Allow group X to read usage-report in tenancy"],
            "context": "billing"}))[0], json!(true));
        assert_eq!(filter_old_statements(&json!({"old":
            ["Allow group X to read foo in tenancy",
             "Allow group X to manage users in tenancy", 42],
            "expected": []})).as_array().unwrap().len(), 1);
    }

    #[test]
    fn last_admin() {
        let groups = json!([{"name": "Administrators", "id": "g1"}]);
        assert_eq!(last_admin_decision(&json!({"groups": groups.clone(),
            "members": [{"user-id": "u1"}], "user": "u1"})),
            json!([true, null]));
        assert_eq!(last_admin_decision(&json!({"groups": groups.clone(),
            "members": [{"user-id": "u1"}, {"user-id": "u1"}],
            "user": "u1"})), json!([false, null]));
        assert_eq!(last_admin_decision(&json!({"groups": [],
            "members": [], "user": "u1"}))[0], json!(false));
        assert_eq!(last_admin_decision(&json!({"groups": groups,
            "members": [{}], "user": "u1"}))[0], json!(false));
        assert_eq!(iam_constants()["max_description"], json!(255));
    }
}
