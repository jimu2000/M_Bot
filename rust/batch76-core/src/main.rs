//! Batch76 pure-logic core: web/routes/iam first half (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
//! Credentials presence-only, never values.
use serde_json::{json, Map, Value};
use std::io::Read;

const ADMIN_TEXT: &str = "当前 Oracle 账号权限不足：该操作需要管理员 profile（Administrators 组成员，或受保护的高级管理员账号），当前账号为低权账号。请切换到管理员账号的 profile 后再试，或请高级管理员操作。";
const MANAGE_TEXT: &str = "当前 Oracle 账号权限不足：该操作需要有管理 IAM 用户权限的账号（Administrators 组，或 MBOT_User_Managers 组成员），当前账号没有管理用户的权限。请切换到有权限的账号的 profile 后再试，或请高级管理员操作。";
const PROTECTED_TEXT: &str = "受保护的高级管理员账号不能在 M_Bot 里修改、删除或增删凭据；请在 OCI 控制台操作，或先由高级管理员把它移出受保护名单。";
const DESC_TEXT: &str = "用户描述不能为空，长度需在 1–400 字符之间";
const BOT_NOTICE: &str = "私钥只显示一次，请立即保存并轮换：本次响应之后面板不再返回该私钥，旧 Key 请及时在 OCI 控制台删除。";
const CURRENT_TEXT: &str = "不能删除该用户：它是当前账号正在使用的 API 用户，删了机器人会立刻失联。请先换账号或换 API 密钥。";
const LAST_ADMIN_TEXT: &str = "不能删除该用户：它是租户里最后一个管理员 （Administrators 组只剩它一人），删了整个租户就没人能管了。请先把另一个用户加进 Administrators 组，再删除它。";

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
fn err(status: i64, msg: Value) -> Value { json!({"status":status,"body":{"ok":false,"error":msg}}) }
fn err_s(status: i64, msg: &str) -> Value { err(status, json!(msg)) }
fn ok(status: i64, body: Map<String, Value>) -> Value {
    let mut b = Map::new();
    b.insert("ok".into(), json!(true));
    for (k, v) in body { b.insert(k, v); }
    json!({"status":status,"body":Value::Object(b)})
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
fn translate(code: &Value, msg: &Value, admin_text: &Value) -> Value {
    if s(code) == "NotAuthorizedOrNotFound" {
        return or_val(admin_text, json!(ADMIN_TEXT));
    }
    if s(msg).contains("description size must be between 1 and 400") {
        return json!(DESC_TEXT);
    }
    msg.clone()
}
fn sanitize(inp: &Value, value: &Value) -> String {
    if let Some(t) = get(inp, "sanitized").as_str() { return t.to_string(); }
    strip(value)
}
fn cap_gate(inp: &Value, kind: &str) -> Option<Value> {
    if truthy(get(inp, "capability_denied")) {
        return Some(err_s(400, if kind == "admin" { ADMIN_TEXT } else { MANAGE_TEXT }));
    }
    if get(inp, "capability").is_object() {
        let cap = obj(get(inp, "capability"));
        let pass = if kind == "admin" {
            truthy(cap.get("is_admin").unwrap_or(&Value::Null))
        } else {
            truthy(cap.get("can_manage").unwrap_or(&Value::Null))
        };
        if pass { return None; }
        let text = if kind == "admin" {
            let a = or_val(get(inp, "admin_text"), json!(ADMIN_TEXT));
            return Some(err(400, a));
        } else { MANAGE_TEXT };
        return Some(err_s(400, text));
    }
    None
}
fn create_error(inp: &Value, label: &str) -> Option<Value> {
    match s(get(inp, "error_stage")) {
        "value" => Some(err(400, or_val(get(inp, "error_text"),
                                         json!(format!("{}失败", label))))),
        "other" | "oci" | "runtime" => {
            let short = or_val(get(inp, "short"),
                               or_val(get(inp, "error_text"), json!("")));
            let status = get(inp, "status").as_i64().unwrap_or(502);
            let status = if status == 0 { 502 } else { status };
            Some(err_s(status, &format!("{}失败：{}", label, s(&short))))
        }
        _ => None,
    }
}
fn name_email(inp: &Value) -> (Map<String, Value>, String, String) {
    let body = obj(get(inp, "body"));
    let name = strip(body.get("name").unwrap_or(&Value::Null));
    let email = strip(body.get("email").unwrap_or(&Value::Null));
    (body, name, email)
}
fn result_user(inp: &Value, result: &Map<String, Value>) -> Value {
    match result.get("user") {
        Some(u) if u.is_object() => u.clone(),
        _ => Value::Object(obj(get(inp, "user"))),
    }
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "translate_iam_message" => json!({"message":
            translate(get(inp,"code"), get(inp,"msg"), get(inp,"admin_text"))}),
        "short_iam_message" => {
            if truthy(get(inp, "authz_failure")) {
                let a = or_val(get(inp, "admin_text"), json!(ADMIN_TEXT));
                return Some(json!({"message": sanitize(inp, &a)}));
            }
            let text = s(get(inp, "text")).to_string();
            let stripped = text.trim().to_string();
            if stripped.starts_with('{') {
                let parsed: Value = if inp.as_object().map(|o| o.contains_key("parsed")).unwrap_or(false) {
                    get(inp, "parsed").clone()
                } else {
                    let mut stream = serde_json::Deserializer::from_str(&stripped)
                        .into_iter::<Value>();
                    match stream.next() {
                        Some(Ok(v)) => v,
                        _ => Value::Null,
                    }
                };
                if parsed.is_object() {
                    let code = strip(get(&parsed, "code"));
                    let msg = strip(get(&parsed, "message"));
                    if !msg.is_empty() {
                        let t = translate(&json!(code), &json!(msg),
                                          get(inp, "admin_text"));
                        return Some(json!({"message": sanitize(inp, &t)}));
                    }
                }
            }
            let m = sanitize(inp, &json!(text));
            let truncated: String = m.chars().take(200).collect();
            json!({"message": truncated})
        }
        "bound_profile" => json!({
            "profile": or_val(get(inp,"bound"),
                              or_val(get(inp,"default"), Value::Null)),
            "server_bound": truthy(get(inp,"bound"))}),
        "data_profile" => {
            if truthy(get(inp, "error")) {
                return denied(get(inp, "error"), 403);
            }
            let requested = strip(get(inp, "requested"));
            let profile = or_val(get(inp, "resolved"),
                or_val(&json!(requested.clone()),
                       or_val(get(inp, "bound"), Value::Null)));
            json!({"profile": profile,
                   "requested": if requested.is_empty() { Value::Null }
                                else { json!(requested) }})
        }
        "iam_cli" => {
            let profile = or_val(get(inp,"profile"),
                                 or_val(get(inp,"bound"), Value::Null));
            let tenancy = or_val(get(inp,"tenancy"),
                                 or_val(get(inp,"compartment"), Value::Null));
            json!({"profile": profile, "tenancy": tenancy,
                   "compartment": get(inp,"compartment"),
                   "call": [{"client": {"profile": profile,
                                        "tenancy": tenancy}}]})
        }
        "is_current_user" => {
            let user = get(inp, "user");
            let current = get(inp, "current");
            json!({"current": truthy(user) && !current.is_null()
                              && user == current})
        }
        "is_current_key" => {
            let fp = strip(get(inp, "fingerprint")).to_lowercase();
            let cur = strip(get(inp, "current_fp")).to_lowercase();
            let user = get(inp, "user");
            let cu = get(inp, "current_user");
            let okk = truthy(user) && !fp.is_empty() && !cur.is_empty()
                && fp == cur && !cu.is_null() && user == cu;
            json!({"current": okk})
        }
        "caller_user" => json!({"caller": get(inp,"bound_user")}),
        "is_super_admin" => json!({"super_admin":
            s(get(inp,"role")) == "super_admin"}),
        "protected_error" => json!({"error":
            if truthy(get(inp,"protected")) { err_s(400, PROTECTED_TEXT) }
            else { Value::Null }}),
        "is_hidden_user" => {
            if !truthy(get(inp, "protected")) {
                return Some(json!({"hidden": false}));
            }
            let caller = strip(get(inp, "caller"));
            let in_list = arr(get(inp, "protected_list")).iter()
                .any(|v| s(v) == caller);
            json!({"hidden": !( !caller.is_empty() && in_list )})
        }
        "authorize_iam" => {
            if truthy(get(inp, "data_denied")) {
                return denied(get(inp, "data_denied"), 403);
            }
            let call = json!({"authorize": {
                "caller": get(inp,"caller"), "action": get(inp,"action"),
                "target": get(inp,"target"), "profile": get(inp,"profile"),
                "bound": get(inp,"bound"),
                "kwargs": Value::Object(obj(get(inp,"kwargs")))}});
            if s(get(inp,"error_stage")) == "authorize"
                || truthy(get(inp,"error_text")) {
                return Some(err(400, or_val(get(inp,"error_text"), json!(""))));
            }
            json!({"authorized": true, "call": [call]})
        }
        "detect_capability" => json!({
            "capability": Value::Object(obj(get(inp,"capability"))),
            "call": [{"detect_capability": {
                "profile": get(inp,"profile"), "tenancy": get(inp,"tenancy"),
                "caller": get(inp,"caller"), "bound": get(inp,"bound")}}]}),
        "admin_capability_error" => {
            let cap = obj(get(inp, "capability"));
            if truthy(cap.get("is_admin").unwrap_or(&Value::Null)) {
                json!({"error": Value::Null})
            } else {
                json!({"error": err(400,
                    or_val(get(inp,"admin_text"), json!(ADMIN_TEXT)))})
            }
        }
        "manage_capability_error" => {
            let cap = obj(get(inp, "capability"));
            if truthy(cap.get("can_manage").unwrap_or(&Value::Null)) {
                json!({"error": Value::Null})
            } else {
                json!({"error": err_s(400, MANAGE_TEXT)})
            }
        }
        "require_manage" => {
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 403);
            }
            json!({"authorized": true, "call": [{"authorize": {
                "action": "manage_protected_list",
                "profile": get(inp,"profile")}}]})
        }
        "list_iam_users_route" => {
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 400);
            }
            if truthy(get(inp, "data_error")) {
                return denied(get(inp, "data_error"), 403);
            }
            match s(get(inp, "error_stage")) {
                "value" => return Some(err(400,
                    or_val(get(inp,"error_text"), json!("未知账号")))),
                "other" | "oci" | "runtime" => {
                    let status = get(inp,"status").as_i64().unwrap_or(502);
                    let status = if status == 0 { 502 } else { status };
                    return Some(err_s(status, &format!("列出用户失败：{}",
                        s(&or_val(get(inp,"error_text"), json!(""))))));
                }
                _ => {}
            }
            let users = if get(inp, "visible").is_array() {
                get(inp, "visible").clone()
            } else {
                json!(arr(get(inp, "users")))
            };
            let hidden = get(inp, "hidden");
            let mut hidden_n: i64 = match hidden {
                Value::Array(a) => a.len() as i64,
                Value::Number(n) => n.as_f64().map(|x| x as i64).unwrap_or(0),
                _ => 0,
            };
            let is_super = if get(inp, "super").is_null() {
                s(get(inp, "role")) == "super_admin"
            } else {
                truthy(get(inp, "super"))
            };
            if !is_super { hidden_n = 0; }
            let profile = or_val(get(inp,"data_profile"),
                                 or_val(get(inp,"profile"), Value::Null));
            let caller = get(inp, "caller").clone();
            ok(200, body_of(vec![
                ("profile", profile),
                ("current_user_suffix", json!(suffix(&caller))),
                ("users", users),
                ("hidden_protected_count", json!(hidden_n)),
                ("call", json!([{"authorize": {"action": "list_users",
                    "profile": get(inp,"profile")}},
                    "data_profile", "iam_cli", "list_users",
                    {"filter": {"caller": caller}}])),
            ]))
        }
        "create_iam_user_route" => {
            let (body, name, email) = name_email(inp);
            if name.is_empty() || email.is_empty() {
                return Some(err_s(400, "用户名与邮箱不能为空"));
            }
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 400);
            }
            if let Some(g) = cap_gate(inp, "manage") { return Some(g); }
            if let Some(e) = create_error(inp, "创建用户") { return Some(e); }
            ok(200, body_of(vec![
                ("user", Value::Object(obj(get(inp,"user")))),
                ("admin", json!(false)),
                ("note", json!("新用户未加入任何组，无任何权限；需要权限请走低权用户入口，或由高级管理员加组。")),
                ("call", json!([{"authorize": {"action": "create_user"}},
                    "iam_cli", "manage_capability",
                    {"create_user": {"name": name, "email": email,
                        "description": or_val(
                            body.get("description").unwrap_or(&Value::Null),
                            Value::Null),
                        "caller": get(inp,"caller")}}])),
            ]))
        }
        "create_admin_route" => {
            let (body, name, email) = name_email(inp);
            if name.is_empty() || email.is_empty() {
                return Some(err_s(400, "用户名与邮箱不能为空"));
            }
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 400);
            }
            if !truthy(body.get("confirm").unwrap_or(&Value::Null)) {
                return Some(err_s(400,
                    "创建高级管理员需显式确认（confirm=true）：该操作会赋予新用户租户最高管理权限，请确认后再提交。"));
            }
            if let Some(g) = cap_gate(inp, "admin") { return Some(g); }
            if let Some(e) = create_error(inp, "创建用户") { return Some(e); }
            let result = obj(get(inp, "result"));
            let mut out = body_of(vec![
                ("user", result_user(inp, &result)),
                ("admin", json!(match result.get("admin") {
                    Some(v) => truthy(v), None => true })),
                ("group_id", result.get("group_id").cloned()
                    .unwrap_or(Value::Null)),
                ("call", json!([{"authorize": {"action": "create_admin"}},
                    "iam_cli", "admin_capability",
                    {"create_admin": {"name": name, "email": email,
                        "description": or_val(
                            body.get("description").unwrap_or(&Value::Null),
                            Value::Null),
                        "caller": get(inp,"caller")}}])),
            ]);
            if let Some(ge) = result.get("group_error") {
                if truthy(ge) { out.insert("group_error".into(), ge.clone()); }
            }
            ok(200, out)
        }
        "create_low_route" => {
            let (body, name, email) = name_email(inp);
            if name.is_empty() || email.is_empty() {
                return Some(err_s(400, "用户名与邮箱不能为空"));
            }
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 400);
            }
            if let Some(g) = cap_gate(inp, "admin") { return Some(g); }
            if let Some(e) = create_error(inp, "创建低权用户") { return Some(e); }
            let result = obj(get(inp, "result"));
            let billing_v = body.get("billing").cloned().unwrap_or(Value::Null);
            let billing = if billing_v.is_null() { true } else { truthy(&billing_v) };
            let manage = truthy(body.get("manage").unwrap_or(&Value::Null));
            ok(200, body_of(vec![
                ("user", result_user(inp, &result)),
                ("id", result.get("id").cloned().unwrap_or(Value::Null)),
                ("groups", json!(arr(result.get("groups")
                    .unwrap_or(&Value::Null)))),
                ("policies", json!(arr(result.get("policies")
                    .unwrap_or(&Value::Null)))),
                ("billing", match result.get("billing") {
                    Some(v) => v.clone(), None => json!(billing) }),
                ("manage", match result.get("manage") {
                    Some(v) => v.clone(), None => json!(manage) }),
                ("role_warning", result.get("role_warning").cloned()
                    .unwrap_or(Value::Null)),
                ("call", json!([{"authorize":
                    {"action": "create_low_priv_user"}},
                    "iam_cli", "admin_capability",
                    {"create_low_priv_user": {"name": name, "email": email,
                        "billing": billing, "manage": manage,
                        "caller": get(inp,"caller")}}])),
            ]))
        }
        "list_protected_route" => {
            if truthy(get(inp, "denied")) {
                return Some(err_s(403, "只有超级管理员可以查看受保护名单。"));
            }
            let mut ocids: Vec<String> = arr(get(inp, "ocids")).iter()
                .map(|v| s(v).to_string()).collect();
            ocids.sort();
            let protected: Vec<Value> = ocids.iter()
                .map(|o| json!({"suffix": suffix(&json!(o))})).collect();
            ok(200, body_of(vec![
                ("protected", json!(protected)),
                ("count", json!(ocids.len())),
                ("call", json!([{"authorize": {"action": Value::Null}},
                                "manage_protected_list"])),
            ]))
        }
        "add_protected_route" => {
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 403);
            }
            let body = obj(get(inp, "body"));
            let mut ocid = strip(body.get("ocid").unwrap_or(&Value::Null));
            if truthy(body.get("seed_current").unwrap_or(&Value::Null)) {
                let caller = strip(get(inp, "caller"));
                if !caller.is_empty() { ocid = caller; }
            }
            let valid = if get(inp, "valid").is_null() {
                ocid.starts_with("ocid1.user.")
            } else {
                truthy(get(inp, "valid"))
            };
            if ocid.is_empty() || !valid {
                return Some(err_s(400,
                    "请提供合法的 OCI 用户 OCID（ocid1.user.… 形态），或用 seed_current 登记当前账号的 API 用户。"));
            }
            if truthy(get(inp,"error_text"))
                || s(get(inp,"error_stage")) == "value" {
                return Some(err(400,
                    or_val(get(inp,"error_text"), json!(""))));
            }
            let count = match get(inp, "updated") {
                Value::Array(a) => json!(a.len()),
                _ => Value::Null,
            };
            ok(200, body_of(vec![
                ("suffix", json!(suffix(&json!(ocid)))),
                ("count", count),
                ("call", json!(["require_manage",
                    {"add_protected": {"suffix": suffix(&json!(ocid))}}])),
            ]))
        }
        "remove_protected_route" => {
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 403);
            }
            let ocid = strip(get(inp, "ocid"));
            let current = arr(get(inp, "current"));
            let in_current = current.iter().any(|v| s(v) == ocid);
            if in_current && current.len() <= 1 {
                return Some(err_s(400,
                    "不能移除最后一个受保护账号：请先登记另一个高级管理员，再移除这一个。"));
            }
            if truthy(get(inp,"error_text"))
                || s(get(inp,"error_stage")) == "value" {
                return Some(err(400,
                    or_val(get(inp,"error_text"), json!(""))));
            }
            let count = match get(inp, "updated") {
                Value::Array(a) => a.len() as i64,
                _ => if in_current {
                    (current.len() as i64 - 1).max(0)
                } else {
                    current.len() as i64
                },
            };
            ok(200, body_of(vec![
                ("suffix", json!(suffix(&json!(ocid)))),
                ("count", json!(count)),
                ("call", json!(["require_manage",
                    {"remove_protected": {"suffix": suffix(&json!(ocid)),
                                          "profile": get(inp,"profile")}}])),
            ]))
        }
        "create_bot_route" => {
            let body = obj(get(inp, "body"));
            let email_raw = strip(body.get("email").unwrap_or(&Value::Null));
            let email = if email_raw.is_empty() {
                "api@example.com".to_string()
            } else { email_raw };
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 400);
            }
            if let Some(g) = cap_gate(inp, "admin") { return Some(g); }
            match s(get(inp, "error_stage")) {
                "value" => return Some(err(400,
                    or_val(get(inp,"error_text"),
                           json!("创建 Bot 用户失败")))),
                "other" | "oci" | "runtime" => {
                    let status = get(inp,"status").as_i64().unwrap_or(502);
                    let status = if status == 0 { 502 } else { status };
                    return Some(err_s(status, &format!("创建 Bot 用户失败：{}",
                        s(&or_val(get(inp,"error_text"), json!(""))))));
                }
                _ => {}
            }
            let result = obj(get(inp, "result"));
            let key = obj(get(inp, "key"));
            let user = result_user(inp, &result);
            let config = if get(inp, "config").is_object() {
                get(inp, "config").clone()
            } else {
                json!({"profile": "api_user",
                       "user": or_val(get(&user, "id"),
                           result.get("id").cloned().unwrap_or(Value::Null)),
                       "fingerprint": key.get("fingerprint").cloned()
                           .unwrap_or(Value::Null),
                       "tenancy": get(inp,"tenancy"),
                       "region": get(inp,"region")})
            };
            ok(200, body_of(vec![
                ("user", user),
                ("name", or_val(result.get("name").unwrap_or(&Value::Null),
                                json!("api_user"))),
                ("group", or_val(result.get("group").unwrap_or(&Value::Null),
                                 json!("Group_for_Api_used"))),
                ("policy", or_val(result.get("policy").unwrap_or(&Value::Null),
                                  json!("Api_User_Policy"))),
                ("key", json!({
                    "fingerprint": key.get("fingerprint").cloned()
                        .unwrap_or(Value::Null),
                    "state": key.get("state").cloned().unwrap_or(Value::Null),
                    "private_present": truthy(key.get("private_present")
                        .unwrap_or(&Value::Null))})),
                ("config", config),
                ("one_time", json!(true)),
                ("role_warning", result.get("role_warning").cloned()
                    .unwrap_or(Value::Null)),
                ("notice", json!(BOT_NOTICE)),
                ("call", json!([{"authorize": {"action": "create_bot_user"}},
                    "iam_cli", "admin_capability",
                    {"create_bot_user": {"group": "Group_for_Api_used",
                        "name": "api_user", "email": email,
                        "policy": "Api_User_Policy",
                        "caller": get(inp,"caller")}},
                    {"create_key": {"caller": get(inp,"caller")}},
                    "decode_pem"])),
            ]))
        }
        "delete_iam_user_route" => {
            if truthy(get(inp,"protected_denied"))
                || truthy(get(inp,"protected")) {
                let v = get(inp, "protected_denied");
                return Some(err_s(400,
                    if !s(v).is_empty() { s(v) } else { PROTECTED_TEXT }));
            }
            if truthy(get(inp, "denied")) {
                return denied(get(inp, "denied"), 400);
            }
            let checks = arr(get(inp, "protected_checks"));
            if truthy(get(inp, "current")) {
                return Some(err_s(400, CURRENT_TEXT));
            }
            if truthy(get(inp, "verify_error")) {
                return Some(err_s(400, s(get(inp,"verify_error"))));
            }
            if checks.first().map(truthy).unwrap_or(false) {
                return Some(err_s(400, PROTECTED_TEXT));
            }
            if truthy(get(inp, "last_error")) {
                return Some(err_s(400, s(get(inp,"last_error"))));
            }
            if truthy(get(inp, "last_admin")) {
                return Some(err_s(400, LAST_ADMIN_TEXT));
            }
            if checks.get(1).map(truthy).unwrap_or(false) {
                return Some(err_s(400, PROTECTED_TEXT));
            }
            match s(get(inp, "error_stage")) {
                "value" => return Some(err(400,
                    or_val(get(inp,"error_text"), json!("删除用户失败")))),
                "other" | "oci" | "runtime" => {
                    let short = or_val(get(inp,"short"),
                        or_val(get(inp,"error_text"), json!("")));
                    let status = get(inp,"status").as_i64().unwrap_or(502);
                    let status = if status == 0 { 502 } else { status };
                    return Some(err_s(status,
                        &format!("删除用户失败：{}", s(&short))));
                }
                _ => {}
            }
            ok(200, body_of(vec![
                ("user_id", get(inp,"id").clone()),
                ("deleted", json!(true)),
                ("call", json!([{"authorize": {"action": "delete_user",
                    "target": get(inp,"id"), "profile": get(inp,"profile")}},
                    "iam_cli", "lock_verify",
                    {"delete_user": {"id": get(inp,"id"),
                        "caller": get(inp,"caller"),
                        "tenancy": get(inp,"tenancy")}}])),
            ]))
        }
        "iam_body_defaults" => {
            let create = json!({"profile": "", "name": "", "email": "",
                                "description": ""});
            json!({
                "create": create,
                "bot": {"profile": "", "email": ""},
                "profile": {"profile": ""},
                "admin": {"profile": "", "name": "", "email": "",
                          "description": "", "confirm": false},
                "low": {"profile": "", "name": "", "email": "",
                        "description": "", "billing": true, "manage": false},
                "protected": {"profile": "", "ocid": "",
                              "seed_current": false},
            })
        }
        "iam_constants" => json!({
            "bot": {"name": "api_user", "email": "api@example.com",
                    "group": "Group_for_Api_used",
                    "policy": "Api_User_Policy"},
            "routes": [
                {"method": "GET", "path": "/api/iam/users"},
                {"method": "POST", "path": "/api/iam/users"},
                {"method": "POST", "path": "/api/iam/users/admin"},
                {"method": "POST", "path": "/api/iam/users/low"},
                {"method": "GET", "path": "/api/iam/protected"},
                {"method": "POST", "path": "/api/iam/protected"},
                {"method": "DELETE", "path": "/api/iam/protected/{ocid}"},
                {"method": "POST", "path": "/api/iam/bot"},
                {"method": "DELETE", "path": "/api/iam/users/{id}"},
            ],
            "reauth_write": true,
        }),
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn translate_desc() {
        let r = dispatch("translate_iam_message",
            &json!({"msg": "description size must be between 1 and 400 x"}))
            .unwrap();
        assert_eq!(r["message"], json!(DESC_TEXT));
    }
    #[test]
    fn protected_gate() {
        let r = dispatch("delete_iam_user_route",
            &json!({"id": "u1", "protected": true})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn bot_defaults() {
        let r = dispatch("create_bot_route", &json!({})).unwrap();
        assert_eq!(r["body"]["name"], json!("api_user"));
        assert_eq!(r["body"]["one_time"], json!(true));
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
