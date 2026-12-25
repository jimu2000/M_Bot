//! Batch77 pure-logic core: web/routes/iam second half (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
//! Credentials presence-only, never values.
use serde_json::{json, Map, Value};
use std::io::Read;

const ADMIN_TEXT: &str = "当前 Oracle 账号权限不足：该操作需要管理员 profile（Administrators 组成员，或受保护的高级管理员账号），当前账号为低权账号。请切换到管理员账号的 profile 后再试，或请高级管理员操作。";
const MANAGE_TEXT: &str = "当前 Oracle 账号权限不足：该操作需要有管理 IAM 用户权限的账号（Administrators 组，或 MBOT_User_Managers 组成员），当前账号没有管理用户的权限。请切换到有权限的账号的 profile 后再试，或请高级管理员操作。";
const PROTECTED_TEXT: &str = "受保护的高级管理员账号不能在 M_Bot 里修改、删除或增删凭据；请在 OCI 控制台操作，或先由高级管理员把它移出受保护名单。";
const BOT_NOTICE: &str = "私钥只显示一次，请立即保存并轮换：本次响应之后面板不再返回该私钥，旧 Key 请及时在 OCI 控制台删除。";
const PWD_NOTICE: &str = "临时密码只显示一次，请立即保存并尽快登录修改：本次响应之后面板不再返回该密码。";
const RESET_LONG: &str = "当前 API 用户重置自己的控制台密码也被 OCI 拒绝。OCI 文档支持用户通过 API 重置自身密码，因此这不是面板主动拦截。请检查该用户是否启用了控制台登录、是否属于 Identity Domains，以及当前 profile 是否指向正确租户和主区域。若为 Identity Domains 用户，请在身份域用户管理中发起密码重置邮件；若为经典 IAM 用户，请在 OCI 控制台的用户资料中检查登录能力后重试。面板不会尝试绕过 OCI 的身份验证或授权。";
const CORRUPT_TEXT: &str = "IAM 角色表文件已损坏，无法列出角色；请检查服务端角色表文件、修复或恢复备份后再重试。";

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
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn obj(v: &Value) -> Map<String, Value> { v.as_object().cloned().unwrap_or_default() }
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn strip(v: &Value) -> String { s(v).trim().to_string() }
fn or_val(a: &Value, b: Value) -> Value { if truthy(a) { a.clone() } else { b } }
fn first_truthy(vals: Vec<&Value>) -> Value {
    for v in vals { if truthy(v) { return v.clone(); } }
    Value::Null
}
fn err(status: i64, msg: Value) -> Value { json!({"status":status,"body":{"ok":false,"error":msg}}) }
fn err_s(status: i64, msg: &str) -> Value { err(status, json!(msg)) }
fn ok(body: Map<String, Value>) -> Value {
    let mut b = Map::new();
    b.insert("ok".into(), json!(true));
    for (k, v) in body { b.insert(k, v); }
    json!({"status":200,"body":Value::Object(b)})
}
fn body_of(pairs: Vec<(&str, Value)>) -> Map<String, Value> {
    pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()
}
fn suffix(v: &Value) -> String {
    let t = s(v);
    if t.is_empty() { return String::new(); }
    let chars: Vec<char> = t.chars().collect();
    let start = chars.len().saturating_sub(4);
    chars[start..].iter().collect()
}
fn denied(v: &Value, status: i64) -> Option<Value> {
    match v {
        Value::Object(o) if !o.is_empty() => Some(v.clone()),
        Value::String(t) if !t.is_empty() => Some(err_s(status, t)),
        _ if truthy(v) => Some(err_s(status, "")),
        _ => None,
    }
}
fn protected(inp: &Value) -> Option<Value> {
    if truthy(get(inp, "protected_denied")) {
        return denied(get(inp, "protected_denied"), 400);
    }
    if truthy(get(inp, "protected")) { return Some(err_s(400, PROTECTED_TEXT)); }
    None
}
fn auth(inp: &Value) -> Option<Value> {
    if truthy(get(inp, "denied")) { return denied(get(inp, "denied"), 400); }
    None
}
fn cap_gate(inp: &Value, kind: &str) -> Option<Value> {
    if truthy(get(inp, "capability_denied")) {
        return Some(err_s(400, if kind == "admin" { ADMIN_TEXT } else { MANAGE_TEXT }));
    }
    if get(inp, "capability").is_object() {
        let cap = obj(get(inp, "capability"));
        let is_admin = truthy(cap.get("is_admin").unwrap_or(&Value::Null));
        let can_manage = truthy(cap.get("can_manage").unwrap_or(&Value::Null));
        if kind == "admin" && !is_admin { return Some(err_s(400, ADMIN_TEXT)); }
        if kind == "manage" && !can_manage { return Some(err_s(400, MANAGE_TEXT)); }
        if kind == "any" && !is_admin && !can_manage {
            return Some(err_s(400, MANAGE_TEXT));
        }
    }
    None
}
fn stage(inp: &Value, label: &str, value_default: Option<&str>,
         use_short: bool, prefix: Option<&str>) -> Option<Value> {
    let raw = s(get(inp, "error_stage")).to_string();
    let st: String = if let Some(p) = prefix {
        if raw == format!("{}_value", p) { "value".into() }
        else if raw == format!("{}_other", p) { "other".into() }
        else { return None; }
    } else { raw };
    if st == "value" {
        let msg = or_val(get(inp, "error_text"),
                         json!(value_default.map(|d| d.to_string())
                               .unwrap_or_else(|| format!("{}失败", label))));
        return Some(err(400, msg));
    }
    if ["other", "oci", "runtime"].contains(&st.as_str()) {
        let exc = if use_short {
            or_val(get(inp, "short"), get(inp, "error_text").clone())
        } else {
            or_val(get(inp, "error_text"), get(inp, "short").clone())
        };
        let exc_s = if exc.is_null() { String::new() } else { s(&exc).to_string() };
        let status = get(inp, "status").as_i64().unwrap_or(502);
        let status = if status == 0 { 502 } else { status };
        return Some(err_s(status, &format!("{}失败：{}", label, exc_s)));
    }
    None
}
fn call(action: Value, extra: Vec<(&str, Value)>) -> Value {
    let mut m = Map::new();
    m.insert("action".into(), action);
    for (k, v) in extra { m.insert(k.into(), v); }
    json!([{"authorize": Value::Object(m)}])
}
fn extend_call(mut base: Value, more: Vec<Value>) -> Value {
    if let Value::Array(a) = &mut base { a.extend(more); }
    base
}
fn role_label(role: &Value) -> Value {
    match s(role) {
        "super_admin" => json!("超级管理员"),
        "iam_admin" => json!("IAM 低权限管理员"),
        "readonly" => json!("只读用户"),
        "bot_api" => json!("Bot API 用户"),
        _ => role.clone(),
    }
}
fn match_group(inp: &Value, group_id: &Value) -> Option<Value> {
    for g in arr(get(inp, "groups")) {
        if g.is_object() && get(&g, "id") == group_id { return Some(g); }
    }
    None
}
fn list_route(inp: &Value, action: &str, label: &str, field: &str,
              value_default: &str) -> Value {
    if let Some(d) = auth(inp) { return d; }
    if truthy(get(inp, "data_denied")) {
        if let Some(d) = denied(get(inp, "data_denied"), 403) { return d; }
    }
    if truthy(get(inp, "data_error")) {
        if let Some(d) = denied(get(inp, "data_error"), 403) { return d; }
    }
    if let Some(e) = stage(inp, label, Some(value_default), true, None) { return e; }
    let profile = or_val(get(inp, "data_profile"),
                         or_val(get(inp, "profile"), Value::Null));
    let mut pairs = vec![
        ("profile", profile),
        (field, json!(arr(get(inp, field)))),
        ("call", extend_call(
            call(json!(action), vec![("profile", get(inp, "profile").clone())]),
            vec![json!("data_profile"), json!("iam_cli"), json!(action)])),
    ];
    if field == "groups" && !get(inp, "id").is_null() {
        pairs.push(("user", get(inp, "id").clone()));
    }
    ok(body_of(pairs))
}
fn delete_named(inp: &Value, action: &str, label: &str, field: &str) -> Value {
    if let Some(d) = auth(inp) { return d; }
    if let Some(g) = cap_gate(inp, "admin") { return g; }
    if let Some(e) = stage(inp, label, None, true, None) { return e; }
    ok(body_of(vec![
        (field, get(inp, "id").clone()),
        ("call", extend_call(
            call(json!(action), vec![("target", get(inp, "id").clone())]),
            vec![json!("iam_cli"), json!("admin_capability"), json!("lock"),
                 json!({action: {"id": get(inp, "id"),
                                 "tenancy": get(inp, "tenancy"),
                                 "caller": get(inp, "caller")}})])),
    ]))
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "list_api_keys_route" => {
            if truthy(get(inp, "hidden")) {
                return Some(err_s(400, "受保护的高级管理员账号的 API Key 只有高级管理员可见。"));
            }
            if let Some(d) = auth(inp) { return Some(d); }
            if let Some(e) = stage(inp, "列出 API Key", Some("未知账号"), false, None) {
                return Some(e);
            }
            ok(body_of(vec![
                ("keys", json!(arr(get(inp, "keys")))),
                ("call", extend_call(
                    call(json!("list_api_keys"), vec![("target", get(inp, "id").clone())]),
                    vec![json!("iam_cli"),
                         json!({"list_api_keys": {"user": get(inp, "id"),
                                                  "caller": get(inp, "caller")}})])),
            ]))
        }
        "upload_api_key_route" => {
            let body = obj(get(inp, "body"));
            let public = strip(&first_truthy(vec![
                body.get("public_key").unwrap_or(&Value::Null),
                body.get("public").unwrap_or(&Value::Null),
                get(inp, "public_key")]));
            if public.is_empty() {
                return Some(err_s(400, "请粘贴或选择一个 RSA 公钥（PEM 格式）"));
            }
            if let Some(p) = protected(inp) { return Some(p); }
            if let Some(d) = auth(inp) { return Some(d); }
            if let Some(e) = stage(inp, "添加 API Key", None, false, None) {
                return Some(e);
            }
            ok(body_of(vec![
                ("key", Value::Object(obj(get(inp, "key")))),
                ("call", extend_call(
                    call(json!("upload_api_key"), vec![("target", get(inp, "id").clone())]),
                    vec![json!({"upload_api_key": {"user": get(inp, "id"),
                                                   "public_present": true,
                                                   "caller": get(inp, "caller")}})])),
            ]))
        }
        "create_api_key_route" => {
            if let Some(p) = protected(inp) { return Some(p); }
            if let Some(d) = auth(inp) { return Some(d); }
            if let Some(e) = stage(inp, "新增 API Key", None, false, None) {
                return Some(e);
            }
            let kd = get(inp, "key_data");
            let mut key = Map::new();
            let mut pem_present = false;
            if let Value::Array(a) = kd {
                if !a.is_empty() {
                    key = obj(&a[0]);
                    pem_present = a.get(1).map(truthy).unwrap_or(false);
                }
            } else if kd.is_object() {
                for (k, v) in obj(kd) {
                    if !["private_key", "pem", "private"].contains(&k.as_str()) {
                        key.insert(k, v);
                    }
                }
                pem_present = truthy(get(kd, "private_present"))
                    || truthy(get(kd, "pem_present"));
            }
            if get(inp, "key").is_object() && truthy(get(inp, "key")) {
                key = obj(get(inp, "key"));
            }
            if !get(inp, "private_present").is_null() {
                pem_present = truthy(get(inp, "private_present"));
            }
            let mut profile_name = get(inp, "id").clone();
            for u in arr(get(inp, "users")) {
                if u.is_object() && get(&u, "id") == get(inp, "id")
                    && truthy(get(&u, "name")) {
                    profile_name = get(&u, "name").clone();
                    break;
                }
            }
            let config = if get(inp, "config").is_object()
                && truthy(get(inp, "config")) {
                get(inp, "config").clone()
            } else {
                json!({"profile": profile_name, "user": get(inp, "id"),
                       "fingerprint": key.get("fingerprint").cloned()
                           .unwrap_or(Value::Null),
                       "tenancy": get(inp, "tenancy"),
                       "region": get(inp, "region")})
            };
            ok(body_of(vec![
                ("key", Value::Object(key)),
                ("private_present", json!(pem_present)),
                ("config", config),
                ("one_time", json!(true)),
                ("notice", json!(BOT_NOTICE)),
                ("call", extend_call(
                    call(json!("create_api_key"), vec![("target", get(inp, "id").clone())]),
                    vec![json!({"create_api_key": {"user": get(inp, "id"),
                                                   "caller": get(inp, "caller")}})])),
            ]))
        }
        "delete_api_key_route" => {
            if let Some(p) = protected(inp) { return Some(p); }
            if let Some(d) = auth(inp) { return Some(d); }
            if truthy(get(inp, "current")) {
                return Some(err_s(400, "不能删除该 API Key：它是当前账号正在签名使用的密钥，删了机器人会立刻失联。请先换 API 密钥。"));
            }
            if let Some(e) = stage(inp, "删除 API Key", None, false, None) {
                return Some(e);
            }
            ok(body_of(vec![
                ("call", extend_call(
                    call(json!("delete_api_key"), vec![("target", get(inp, "id").clone())]),
                    vec![json!("iam_cli"),
                         json!({"delete_api_key": {"user": get(inp, "id"),
                                                   "fingerprint": get(inp, "fingerprint"),
                                                   "caller": get(inp, "caller")}})])),
            ]))
        }
        "reset_password_route" => {
            if let Some(p) = protected(inp) { return Some(p); }
            if let Some(d) = auth(inp) { return Some(d); }
            let st = s(get(inp, "error_stage"));
            if st == "value" {
                return Some(err(400, or_val(get(inp, "error_text"),
                                             json!("重置密码失败"))));
            }
            if ["other", "oci", "runtime"].contains(&st) {
                let text = s(get(inp, "error_text")).to_string();
                let status = get(inp, "status").as_i64().unwrap_or(502);
                let status = if status == 0 { 502 } else { status };
                if truthy(get(inp, "current"))
                    && (text.contains("NotAuthorizedOrNotFound")
                        || text.contains("PATCH request failed")) {
                    return Some(err_s(status, RESET_LONG));
                }
                return Some(err_s(status, &format!("重置密码失败：{}", text)));
            }
            let present = if get(inp, "password_present").is_null() {
                true
            } else { truthy(get(inp, "password_present")) };
            ok(body_of(vec![
                ("password_present", json!(present)),
                ("one_time", json!(true)),
                ("notice", json!(PWD_NOTICE)),
                ("call", extend_call(
                    call(json!("reset_password"), vec![("target", get(inp, "id").clone())]),
                    vec![json!("iam_cli"),
                         json!({"reset_password": {"user": get(inp, "id"),
                                                   "caller": get(inp, "caller")}})])),
            ]))
        }
        "update_iam_user_route" => {
            if let Some(p) = protected(inp) { return Some(p); }
            if let Some(d) = auth(inp) { return Some(d); }
            let body = obj(get(inp, "body"));
            let desc = body.get("description").cloned().unwrap_or(Value::Null);
            let email = body.get("email").cloned().unwrap_or(Value::Null);
            if desc.is_null() && email.is_null() {
                return Some(err_s(400, "description 与 email 至少要传一个"));
            }
            if let Some(g) = cap_gate(inp, "manage") { return Some(g); }
            if let Some(e) = stage(inp, "修改用户", None, true, None) {
                return Some(e);
            }
            ok(body_of(vec![
                ("user", Value::Object(obj(get(inp, "user")))),
                ("call", extend_call(
                    call(json!("update_user"), vec![("target", get(inp, "id").clone())]),
                    vec![json!("iam_cli"), json!("manage_capability"),
                         json!({"update_user": {"user": get(inp, "id"),
                                                "description": desc,
                                                "email": email,
                                                "caller": get(inp, "caller")}})])),
            ]))
        }
        "add_to_group_route" => {
            let body = obj(get(inp, "body"));
            let group_id = strip(&first_truthy(vec![
                body.get("group_id").unwrap_or(&Value::Null),
                body.get("group").unwrap_or(&Value::Null),
                get(inp, "group_id")]));
            if group_id.is_empty() {
                return Some(err_s(400, "group_id 不能为空"));
            }
            if let Some(p) = protected(inp) { return Some(p); }
            if truthy(get(inp, "data_denied")) {
                if let Some(d) = denied(get(inp, "data_denied"), 403) {
                    return Some(d);
                }
            }
            if let Some(e) = stage(inp, "加组", None, true, Some("list")) {
                return Some(e);
            }
            let m = match match_group(inp, &json!(group_id)) {
                Some(m) => m,
                None => return Some(err_s(400, "租户下找不到该组")),
            };
            let resolved = strip(get(&m, "name"));
            if let Some(d) = auth(inp) { return Some(d); }
            if let Some(g) = cap_gate(inp, "any") { return Some(g); }
            if let Some(e) = stage(inp, "加组", None, true, None) {
                return Some(e);
            }
            let resolved_v = if resolved.is_empty() { Value::Null }
                             else { json!(resolved) };
            ok(body_of(vec![
                ("user", get(inp, "id").clone()),
                ("group", json!(group_id)),
                ("group_name", resolved_v.clone()),
                ("call", extend_call(
                    call(json!("add_to_group"), vec![
                        ("target", get(inp, "id").clone()),
                        ("group_name", resolved_v),
                        ("is_admin", json!(resolved == "Administrators"))]),
                    vec![json!("iam_cli"), json!("list_groups"),
                         json!("admin_manage_capability"),
                         json!({"add_to_group": {"user": get(inp, "id"),
                                                 "group": group_id,
                                                 "group_name": null,
                                                 "tenancy": get(inp, "tenancy"),
                                                 "caller": get(inp, "caller")}})])),
            ]))
        }
        "list_groups_route" => list_route(inp, "delete_group", "列出组",
                                          "groups", "未知账号"),
        "list_policies_route" => list_route(inp, "delete_policy",
                                            "列出 Policy", "policies",
                                            "未知账号"),
        "list_user_groups_route" => list_route(inp, "view_user", "列出用户组",
                                               "groups", "列出用户组失败"),
        "remove_from_group_route" => {
            if let Some(p) = protected(inp) { return Some(p); }
            if truthy(get(inp, "data_denied")) {
                if let Some(d) = denied(get(inp, "data_denied"), 403) {
                    return Some(d);
                }
            }
            let group_id = or_val(get(inp, "group"),
                                  get(inp, "group_id").clone());
            if let Some(e) = stage(inp, "移出组", None, true, Some("list")) {
                return Some(e);
            }
            let m = match match_group(inp, &group_id) {
                Some(m) => m,
                None => return Some(err_s(400, "租户下找不到该组")),
            };
            let resolved = strip(get(&m, "name"));
            if let Some(d) = auth(inp) { return Some(d); }
            if let Some(g) = cap_gate(inp, "any") { return Some(g); }
            if truthy(get(inp, "protected_recheck")) {
                return Some(err_s(400, PROTECTED_TEXT));
            }
            if resolved == "Administrators" && truthy(get(inp, "current")) {
                return Some(err_s(400, "不能把当前账号正在使用的 API 用户移出 Administrators 组，移出后机器人会立刻失联。请先换账号或换 API 密钥。"));
            }
            if let Some(e) = stage(inp, "移出组", None, true, None) {
                return Some(e);
            }
            let resolved_v = if resolved.is_empty() { Value::Null }
                             else { json!(resolved) };
            ok(body_of(vec![
                ("user", get(inp, "id").clone()),
                ("group", group_id.clone()),
                ("group_name", json!(resolved)),
                ("call", extend_call(
                    call(json!("remove_from_group"), vec![
                        ("target", get(inp, "id").clone()),
                        ("group_name", resolved_v),
                        ("is_admin", json!(resolved == "Administrators"))]),
                    vec![json!("iam_cli"), json!("list_groups"),
                         json!("admin_manage_capability"), json!("lock"),
                         json!("protected_recheck"),
                         json!({"remove_from_group": {"user": get(inp, "id"),
                                                      "group": group_id,
                                                      "group_name": null,
                                                      "tenancy": get(inp, "tenancy"),
                                                      "caller": get(inp, "caller")}})])),
            ]))
        }
        "delete_policy_route" => delete_named(inp, "delete_policy",
                                              "删除 Policy", "policy"),
        "delete_group_route" => delete_named(inp, "delete_group",
                                             "删除组", "group"),
        "delete_mfa_route" => {
            if let Some(p) = protected(inp) { return Some(p); }
            if let Some(d) = auth(inp) { return Some(d); }
            if let Some(e) = stage(inp, "删除 MFA 设备", None, true, None) {
                return Some(e);
            }
            ok(body_of(vec![
                ("call", extend_call(
                    call(json!("delete_mfa"), vec![("target", get(inp, "id").clone())]),
                    vec![json!("iam_cli"),
                         json!({"delete_mfa": {"user": get(inp, "id"),
                                               "device": get(inp, "device"),
                                               "caller": get(inp, "caller")}})])),
            ]))
        }
        "update_policy_route" => {
            if let Some(d) = auth(inp) { return Some(d); }
            let body = obj(get(inp, "body"));
            let mut statements = body.get("statements").cloned()
                .unwrap_or(Value::Null);
            if statements.is_null() {
                statements = or_val(get(inp, "statements"), json!([]));
            }
            let valid = match &statements {
                Value::Array(a) => !a.is_empty() && a.iter().all(|x| {
                    x.as_str().map(|t| !t.trim().is_empty()).unwrap_or(false)
                }),
                _ => false,
            };
            if !valid {
                return Some(err_s(400, "statements 必须是非空字符串列表"));
            }
            if let Some(g) = cap_gate(inp, "admin") { return Some(g); }
            if let Some(e) = stage(inp, "修改 Policy", None, true, None) {
                return Some(e);
            }
            let result = obj(get(inp, "result"));
            let policy = result.get("policy").cloned()
                .unwrap_or_else(|| get(inp, "id").clone());
            ok(body_of(vec![
                ("policy", policy),
                ("call", extend_call(
                    call(json!("manage_policy"), vec![("target", get(inp, "id").clone())]),
                    vec![json!("iam_cli"), json!("admin_capability"),
                         json!({"update_policy": {"id": get(inp, "id"),
                                                  "statements": statements,
                                                  "caller": get(inp, "caller")}})])),
            ]))
        }
        "iam_capability_route" => {
            if let Some(d) = auth(inp) { return Some(d); }
            if truthy(get(inp, "data_denied")) {
                if let Some(d) = denied(get(inp, "data_denied"), 403) {
                    return Some(d);
                }
            }
            if truthy(get(inp, "data_error")) {
                if let Some(d) = denied(get(inp, "data_error"), 403) {
                    return Some(d);
                }
            }
            if let Some(e) = stage(inp, "识别账号能力", Some("未知账号"),
                                   true, None) {
                return Some(e);
            }
            let mut data = obj(get(inp, "data"));
            let is_super = if get(inp, "super").is_null() {
                s(data.get("role").unwrap_or(&Value::Null)) == "super_admin"
            } else { truthy(get(inp, "super")) };
            if !is_super { data.insert("groups".into(), json!([])); }
            let profile = or_val(get(inp, "data_profile"),
                                 or_val(get(inp, "profile"), Value::Null));
            data.insert("profile".into(), profile);
            data.insert("admin_profile_required_text".into(),
                        json!("该操作需要管理员 profile（Administrators 组成员，或受保护的高级管理员账号）。"));
            data.insert("call".into(), extend_call(
                call(json!("list_users"),
                     vec![("profile", get(inp, "profile").clone())]),
                vec![json!("data_profile"), json!("iam_cli"),
                     json!("detect_capability")]));
            ok(data)
        }
        "list_roles_route" => {
            if truthy(get(inp, "denied")) {
                if let Some(d) = denied(get(inp, "denied"), 403) {
                    return Some(d);
                }
            }
            if s(get(inp, "error_stage")) == "corrupt"
                || truthy(get(inp, "corrupt")) {
                let status = get(inp, "status").as_i64().unwrap_or(500);
                return Some(err_s(if status == 0 { 500 } else { status },
                                  CORRUPT_TEXT));
            }
            let roles = obj(get(inp, "roles"));
            let mut keys: Vec<&String> = roles.keys().collect();
            keys.sort();
            let items: Vec<Value> = keys.iter().map(|k| {
                json!({"suffix": suffix(&json!(k)), "role": roles[*k],
                       "label": role_label(&roles[*k])})
            }).collect();
            let count = items.len();
            ok(body_of(vec![
                ("roles", json!(items)),
                ("count", json!(count)),
                ("call", call(Value::Null,
                              vec![("action2", json!("manage_roles"))])),
            ]))
        }
        "set_role_route" => {
            if truthy(get(inp, "denied")) {
                if let Some(d) = denied(get(inp, "denied"), 403) {
                    return Some(d);
                }
            }
            let body = obj(get(inp, "body"));
            let ocid = strip(&or_val(body.get("ocid").unwrap_or(&Value::Null),
                                     get(inp, "ocid").clone()));
            let role = strip(&or_val(body.get("role").unwrap_or(&Value::Null),
                                     get(inp, "role").clone()));
            let valid = if get(inp, "valid").is_null() {
                ocid.starts_with("ocid1.user.") && ocid.chars().count() > 11
            } else { truthy(get(inp, "valid")) };
            if !valid {
                return Some(err_s(400, "请提供合法的 OCI 用户 OCID（ocid1.user.… 形态）。"));
            }
            if !["super_admin", "iam_admin", "readonly", "bot_api"]
                .contains(&role.as_str()) {
                return Some(err_s(400, &format!(
                    "未知角色：{}（只允许 super_admin, iam_admin, readonly, bot_api）",
                    role)));
            }
            if truthy(get(inp, "protected")) && role != "super_admin" {
                return Some(err_s(400, &format!(
                    "受保护的高级管理员只能是超级管理员角色，不能改成 {}。",
                    s(&role_label(&json!(role))))));
            }
            let st = s(get(inp, "error_stage"));
            if st == "corrupt" || truthy(get(inp, "corrupt")) {
                let status = get(inp, "status").as_i64().unwrap_or(500);
                return Some(err_s(if status == 0 { 500 } else { status },
                                  "角色表已损坏"));
            }
            if st == "value" {
                return Some(err(400, or_val(get(inp, "error_text"),
                                             json!("保存角色失败"))));
            }
            if st == "os" || st == "other" {
                let status = get(inp, "status").as_i64().unwrap_or(500);
                return Some(err_s(if status == 0 { 500 } else { status },
                    "保存角色失败：服务端写盘错误，请检查磁盘空间与角色表文件权限后重试。"));
            }
            let old_roles = obj(get(inp, "old_roles"));
            let old = if !get(inp, "old").is_null() {
                get(inp, "old").clone()
            } else {
                old_roles.get(&ocid).cloned().unwrap_or(Value::Null)
            };
            ok(body_of(vec![
                ("suffix", json!(suffix(&json!(ocid)))),
                ("old", old),
                ("role", json!(role)),
                ("label", role_label(&json!(role))),
                ("call", extend_call(
                    call(Value::Null, vec![("action2", json!("manage_roles"))]),
                    vec![json!({"set_role": {"ocid_suffix": suffix(&json!(ocid)),
                                             "role": role}})])),
            ]))
        }
        "iam2_body_defaults" => json!({
            "upload": {"profile": "", "public_key": ""},
            "profile": {"profile": ""},
            "update": {"profile": "", "description": null, "email": null},
            "add": {"profile": "", "group_id": "", "group_name": ""},
            "update_policy": {"profile": "", "statements": []},
            "set_role": {"ocid": "", "role": ""},
        }),
        "iam2_constants" => json!({
            "roles": ["super_admin", "iam_admin", "readonly", "bot_api"],
            "role_labels": {"super_admin": "超级管理员",
                            "iam_admin": "IAM 低权限管理员",
                            "readonly": "只读用户",
                            "bot_api": "Bot API 用户"},
            "corrupt_text": CORRUPT_TEXT,
            "reauth_write": true,
            "routes": [
                {"method": "GET", "path": "/api/iam/users/{id}/keys"},
                {"method": "POST", "path": "/api/iam/users/{id}/keys/upload"},
                {"method": "POST", "path": "/api/iam/users/{id}/keys"},
                {"method": "DELETE", "path": "/api/iam/users/{id}/keys/{fingerprint}"},
                {"method": "POST", "path": "/api/iam/users/{id}/reset-password"},
                {"method": "PATCH", "path": "/api/iam/users/{id}"},
                {"method": "POST", "path": "/api/iam/users/{id}/groups"},
                {"method": "GET", "path": "/api/iam/groups"},
                {"method": "GET", "path": "/api/iam/policies"},
                {"method": "GET", "path": "/api/iam/users/{id}/groups"},
                {"method": "DELETE", "path": "/api/iam/users/{id}/groups/{group}"},
                {"method": "DELETE", "path": "/api/iam/policies/{id}"},
                {"method": "DELETE", "path": "/api/iam/groups/{id}"},
                {"method": "DELETE", "path": "/api/iam/users/{id}/mfa/{device}"},
                {"method": "PATCH", "path": "/api/iam/policies/{id}"},
                {"method": "GET", "path": "/api/iam/capability"},
                {"method": "GET", "path": "/api/iam/roles"},
                {"method": "POST", "path": "/api/iam/roles"},
            ],
        }),
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hidden_keys_gate() {
        let r = dispatch("list_api_keys_route",
            &json!({"id": "u1", "hidden": true})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn current_key_gate() {
        let r = dispatch("delete_api_key_route",
            &json!({"id": "u1", "current": true})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn set_role_ok() {
        let r = dispatch("set_role_route",
            &json!({"body": {"ocid": "ocid1.user.oc1..aaaaaaa1",
                             "role": "readonly"}})).unwrap();
        assert_eq!(r["body"]["label"], json!("只读用户"));
    }
    #[test]
    fn unknown_op_none() {
        assert!(dispatch("nope", &json!({})).is_none());
    }
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"schema_version":1,"ok":false,
                          "error":{"code":code,"message":msg}}));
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
        Some(result) => println!("{}", json!({"schema_version":1,"ok":true,
                                             "result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}
