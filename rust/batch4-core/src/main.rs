//! M.Bot batch4 pure logic core: confirm + markup (shadow pool).
//! stdin one schema_version=1 JSON envelope, stdout one JSON object.
//! No network/file/env/time access; now/pending arrive via input.
use serde_json::{json, Map, Value};
use std::io::Read;

const CONFIRM_TTL_SECONDS: f64 = 600.0;
const REAUTH_TTL_SECONDS: f64 = 600.0;

const NONCE_REQUIRED: &[&str] = &[
    "delgroup", "delpolicy", "rmgroup", "deluser", "delapikey",
    "terminate", "delvol", "delpubip", "delbucket", "batchterminate",
    "delbb", "delbbsel", "delibbsel", "resetadminpw",
];
const REAUTH_REQUIRED: &[&str] = &["delgroup", "delpolicy", "rmgroup"];
const UNMIGRATED: &[&str] = &[
    "start", "stop", "restart", "changeip", "resize", "dd",
    "restorebb", "bootswap", "bootshrink", "deloldestbb", "delipv6",
    "delobj", "delplan", "delmfa", "addadmin", "addiamuser",
    "addlowpriv", "createbotuser", "createapikey", "resetpwd",
    "userdesc", "useremail", "batchstart", "batchstop",
    "batchrestart", "createsender", "openport", "restartsvc",
    "restartbot", "upgrade", "rename",
];

const ERR_MISSING: &str = "确认已过期或不存在，请重新打开列表再点一次删除（确认只在发起后 10 分钟内有效，且只能用一次）。";
const ERR_TIMEOUT: &str = "确认已超时（超过 10 分钟），请重新打开列表再点一次删除。";
const ERR_NO_TARGET: &str = "确认记录缺少目标，请重新打开列表再点一次删除。";
const ERR_MISMATCH: &str =
    "确认目标与发起时不一致（列表可能已变化），已拒绝执行；请重新打开列表再点一次删除。";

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

fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Bool(b) => if *b { "True" } else { "False" }.to_string(),
        Value::Number(n) => n.to_string(),
        _ => String::new(),
    }
}

fn num(v: &Value) -> f64 {
    v.as_f64().unwrap_or(0.0)
}

fn action_classify(action: &Value) -> Value {
    let a = action.as_str().unwrap_or("\0");
    json!({
        "nonce_required": NONCE_REQUIRED.contains(&a),
        "reauth_required": REAUTH_REQUIRED.contains(&a),
        "unmigrated": UNMIGRATED.contains(&a),
    })
}

fn confirm_target_tail(target_id: &Value) -> String {
    if !truthy(target_id) {
        return String::new();
    }
    let cleaned: Vec<char> = py_str(target_id)
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect();
    if cleaned.is_empty() {
        return String::new();
    }
    let start = cleaned.len().saturating_sub(8);
    cleaned[start..].iter().collect()
}

fn build_confirm_callback(inp: &Map<String, Value>) -> Value {
    let action = py_str(inp.get("action").unwrap_or(&Value::Null));
    let idx = py_str(inp.get("idx").unwrap_or(&Value::Null));
    let tail = confirm_target_tail(inp.get("target_id").unwrap_or(&Value::Null));
    if tail.is_empty() {
        json!(format!("c:{action}:{idx}"))
    } else {
        json!(format!("c:{action}:{idx}:{tail}"))
    }
}

fn pending_map(v: &Value) -> Map<String, Value> {
    match v {
        Value::Object(o) => o.clone(),
        _ => Map::new(),
    }
}

fn register_pending(inp: &Map<String, Value>) -> Value {
    let mut pending = pending_map(inp.get("pending").unwrap_or(&Value::Null));
    let action = py_str(inp.get("action").unwrap_or(&Value::Null));
    let idx = py_str(inp.get("idx").unwrap_or(&Value::Null));
    let record = json!({
        "target_id": inp.get("target_id").cloned().unwrap_or(Value::Null),
        "target_name": inp.get("target_name").cloned().unwrap_or(Value::Null),
        "created_at": inp.get("now").cloned().unwrap_or(Value::Null),
    });
    pending.insert(format!("{action}:{idx}"), record.clone());
    json!({"pending": pending, "record": record})
}

fn validate_pending(inp: &Map<String, Value>) -> Value {
    let mut pending = pending_map(inp.get("pending").unwrap_or(&Value::Null));
    let action = py_str(inp.get("action").unwrap_or(&Value::Null));
    let idx = py_str(inp.get("idx").unwrap_or(&Value::Null));
    let key = format!("{action}:{idx}");
    let now = num(inp.get("now").unwrap_or(&Value::Null));
    let record = match pending.get(&key) {
        Some(Value::Object(o)) => o.clone(),
        _ => {
            return json!({"ok": false, "error": ERR_MISSING,
                          "target_id": Value::Null, "pending": pending})
        }
    };
    let created = record.get("created_at").map(num).unwrap_or(0.0);
    if now - created > CONFIRM_TTL_SECONDS {
        pending.shift_remove(&key);
        return json!({"ok": false, "error": ERR_TIMEOUT,
                      "target_id": Value::Null, "pending": pending});
    }
    let target_id = record.get("target_id").cloned().unwrap_or(Value::Null);
    if !truthy(&target_id) {
        return json!({"ok": false, "error": ERR_NO_TARGET,
                      "target_id": Value::Null, "pending": pending});
    }
    let tail = inp.get("tail").unwrap_or(&Value::Null);
    if !truthy(tail) || py_str(tail) != confirm_target_tail(&target_id) {
        return json!({"ok": false, "error": ERR_MISMATCH,
                      "target_id": Value::Null, "pending": pending});
    }
    if truthy(inp.get("consume").unwrap_or(&Value::Null)) {
        pending.shift_remove(&key);
    }
    json!({"ok": true, "error": Value::Null, "target_id": target_id,
           "pending": pending})
}

fn normalize_markup(v: &Value) -> Value {
    match v {
        Value::Null => Value::Null,
        Value::Object(o) => {
            let kb = o.get("inline_keyboard").unwrap_or(&Value::Null);
            if truthy(kb) {
                v.clone()
            } else {
                Value::Null
            }
        }
        _ => v.clone(),
    }
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    let get = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    Some(match op {
        "action_classify" => action_classify(&get("action")),
        "confirm_target_tail" => json!(confirm_target_tail(&get("target_id"))),
        "build_confirm_callback" => build_confirm_callback(inp),
        "register_pending" => register_pending(inp),
        "validate_pending" => validate_pending(inp),
        "is_reauth_valid" => json!(num(&get("now")) < num(&get("until"))),
        "mark_reauth" => {
            let now = get("now");
            match now.as_i64() {
                Some(i) => json!(i + REAUTH_TTL_SECONDS as i64),
                None => json!(num(&now) + REAUTH_TTL_SECONDS),
            }
        }
        "markup_equal" => {
            json!(normalize_markup(&get("old")) == normalize_markup(&get("new")))
        }
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!(
        "{}",
        json!({"schema_version": 1, "ok": false,
               "error": {"code": code, "message": message}})
    );
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if raw.len() > 1_048_576 {
        fail("bad_input", "stdin exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(e) => fail("bad_json", &e.to_string()),
    };
    let obj = match req.as_object() {
        Some(o) => o,
        None => fail("bad_input", "request must be an object"),
    };
    if obj.get("schema_version").and_then(Value::as_i64) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match obj.get("op").and_then(Value::as_str) {
        Some(s) => s.to_string(),
        None => fail("bad_input", "op must be a string"),
    };
    let empty = Map::new();
    let inp = match obj.get("input") {
        Some(Value::Object(o)) => o,
        Some(_) => fail("bad_input", "input must be an object"),
        None => &empty,
    };
    match dispatch(&op, inp) {
        Some(result) => println!(
            "{}",
            json!({"schema_version": 1, "ok": true, "result": result})
        ),
        None => fail("unknown_op", &format!("unknown op: {op}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn classify_sets() {
        let r = action_classify(&json!("delgroup"));
        assert_eq!(r["nonce_required"], json!(true));
        assert_eq!(r["reauth_required"], json!(true));
        assert_eq!(r["unmigrated"], json!(false));
        assert_eq!(action_classify(&json!("start"))["unmigrated"], json!(true));
    }

    #[test]
    fn tail_rules() {
        assert_eq!(confirm_target_tail(&json!("ocid1.x.abcdef123456")), "ef123456");
        assert_eq!(confirm_target_tail(&json!("")), "");
        assert_eq!(confirm_target_tail(&Value::Null), "");
        assert_eq!(confirm_target_tail(&json!("---")), "");
        assert_eq!(confirm_target_tail(&json!("目标-éè-abcdef123456")), "ef123456");
        assert_eq!(confirm_target_tail(&json!("éè中文")), "");
    }

    #[test]
    fn validate_ttl_and_consume() {
        let inp: Map<String, Value> = serde_json::from_value(json!({
            "pending": {"terminate:2": {"target_id": "id-abcdef123456",
                        "target_name": "v", "created_at": 1000}},
            "action": "terminate", "idx": 2, "tail": "ef123456",
            "consume": true, "now": 1600
        }))
        .unwrap();
        let r = validate_pending(&inp);
        assert_eq!(r["ok"], json!(true));
        assert!(r["pending"].as_object().unwrap().is_empty());
        let mut inp2 = inp.clone();
        inp2.insert("now".into(), json!(1601));
        assert_eq!(validate_pending(&inp2)["error"], json!(ERR_TIMEOUT));
    }

    #[test]
    fn markup_empty_equivalence() {
        assert_eq!(normalize_markup(&json!({})), Value::Null);
        assert_eq!(normalize_markup(&json!({"inline_keyboard": []})), Value::Null);
        assert_ne!(normalize_markup(&json!({"inline_keyboard": [[1]]})), Value::Null);
    }
}
