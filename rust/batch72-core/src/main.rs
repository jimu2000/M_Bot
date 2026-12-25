//! Batch72 pure-logic core: web/routes/boot_backups (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
use serde_json::{json, Map, Value};
use std::io::Read;

const TTL: f64 = 30.0;
const AD_PLACEHOLDER: &str = "xxxx:AP-SINGAPORE-1-AD-1";
const SUBNET_PLACEHOLDER: &str = "ocid1.subnet.oc1..xxxxxxxx";
const KEYS_PLACEHOLDER: &str = "/path/to/keys.pub";
const A1_SHAPE: &str = "VM.Standard.A1.Flex";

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
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn s(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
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
        Value::Bool(b) => {
            if *b {
                1.0
            } else {
                0.0
            }
        }
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        _ => 0.0,
    }
}
fn num_out(x: f64) -> Value {
    if x == x.trunc() && x.abs() < 1e15 {
        json!(x as i64)
    } else {
        json!(x)
    }
}
fn or_val<'a>(a: &'a Value, b: &'a Value) -> &'a Value {
    if truthy(a) {
        a
    } else {
        b
    }
}
fn err_route(stage: &str, text: &Value) -> Value {
    let t = if truthy(text) { s(text).to_string() } else { String::new() };
    // text may be non-string truthy: Python `text or ""` keeps it; fixtures use str
    let t = if truthy(text) && !text.is_string() {
        py_str(text)
    } else {
        t
    };
    if stage == "oci" || stage.ends_with("_oci") {
        err(502, format!("<oci_error:{}>", t))
    } else {
        err(400, t)
    }
}
fn entries(cache: &Value) -> Vec<Value> {
    arr(cache).into_iter().filter(|e| e.is_object()).collect()
}
fn key_of(e: &Value) -> Vec<Value> {
    arr(get(e, "key"))
}
fn cache_lookup(cache: &Value, key: &[Value], refresh: &Value, now: &Value) -> Option<Value> {
    if truthy(refresh) {
        return None;
    }
    for e in entries(cache) {
        if key_of(&e) == key && num(now) < num(get(&e, "expires")) {
            let p = get(&e, "payload").clone();
            if !p.is_null() {
                return Some(p);
            }
        }
    }
    None
}
fn cache_store(cache: &Value, key: &[Value], payload: &Value, now: &Value) -> (Vec<Value>, Value) {
    let expires = num(now) + TTL;
    let mut kept: Vec<Value> = entries(cache)
        .into_iter()
        .filter(|e| key_of(e) != key)
        .collect();
    kept.push(json!({"key":key,"expires":num_out(expires),"payload":payload}));
    (kept, num_out(expires))
}
fn prof_of(inp: &Value) -> Value {
    let body = get(inp, "body");
    or_val(get(inp, "profile"), or_val(get(body, "profile"), get(inp, "default"))).clone()
}

fn op_clear_boot_cache(inp: &Value) -> Value {
    let cache = entries(get(inp, "cache"));
    let profile = get(inp, "profile").clone();
    let kept: Vec<Value> = if profile.is_null() {
        Vec::new()
    } else {
        cache
            .iter()
            .filter(|e| {
                let k = key_of(e);
                !( !k.is_empty() && k[0] == profile )
            })
            .cloned()
            .collect()
    };
    let cleared = cache.len() - kept.len();
    json!({"cache":kept,"cleared":cleared,"profile":profile})
}

fn format_backup_val(b: &Value) -> Value {
    let size = if !get(b, "sizeInGBs").is_null() {
        get(b, "sizeInGBs").clone()
    } else {
        get(b, "size-in-gbs").clone()
    };
    json!({
        "backupId": or_val(get(b,"backupId"), get(b,"id")),
        "displayName": or_val(get(b,"displayName"), get(b,"display-name")),
        "bootVolumeId": or_val(get(b,"bootVolumeId"), get(b,"boot-volume-id")),
        "sizeInGBs": size,
        "lifecycleState": or_val(get(b,"lifecycleState"), get(b,"lifecycle-state")),
        "sourceType": or_val(get(b,"sourceType"), get(b,"source-type")),
        "type": get(b,"type"),
        "timeCreated": or_val(get(b,"timeCreated"), get(b,"time-created")),
        "imageId": or_val(get(b,"imageId"), get(b,"image-id")),
    })
}
fn op_format_backup(inp: &Value) -> Value {
    if get(inp, "backup").is_object() {
        format_backup_val(get(inp, "backup"))
    } else {
        format_backup_val(inp)
    }
}

fn op_fmt_backup_time(inp: &Value) -> Value {
    let v = get(inp, "value");
    if !truthy(v) {
        return json!("未知时间");
    }
    let text = if v.is_string() {
        s(v).to_string()
    } else {
        py_str(v)
    };
    let chars: Vec<char> = text.chars().collect();
    if chars.len() >= 16 && chars[10] == 'T' {
        let head: String = chars[..10].iter().collect();
        let hm: String = chars[11..16].iter().collect();
        return json!(format!("{} {}", head, hm));
    }
    json!(text)
}

fn shape_parts(detected: &Value) -> (Value, Value, Value) {
    if detected.is_object() {
        (
            get(detected, "shape").clone(),
            get(detected, "ocpus").clone(),
            get(detected, "memory").clone(),
        )
    } else if detected.is_array() && !arr(detected).is_empty() {
        let a = arr(detected);
        (
            a[0].clone(),
            a.get(1).cloned().unwrap_or(Value::Null),
            a.get(2).cloned().unwrap_or(Value::Null),
        )
    } else {
        (Value::Null, Value::Null, Value::Null)
    }
}

fn op_resolve_restore_shape(inp: &Value) -> Value {
    let mut body_shape = get(inp, "body_shape").clone();
    if body_shape.is_null() {
        body_shape = get(get(inp, "body"), "shape").clone();
    }
    if truthy(&body_shape) && body_shape != json!("auto") {
        if s(&body_shape).ends_with(".Flex") {
            return json!({"shape":body_shape,
                          "ocpus":or_val(get(inp,"ocpus"), &json!(1)),
                          "memory":or_val(get(inp,"memory"), &json!(6)),
                          "call":{"get_source":false}});
        }
        return json!({"shape":body_shape,"ocpus":null,"memory":null,
                      "call":{"get_source":false}});
    }
    let (shape, mut ocpus, mut memory) = shape_parts(get(inp, "detected"));
    if !truthy(&shape) {
        return json!({"shape":A1_SHAPE,"ocpus":1,"memory":6,
                      "call":{"get_source":true}});
    }
    if ocpus.is_null() {
        ocpus = get(inp, "ocpus").clone();
    }
    if memory.is_null() {
        memory = get(inp, "memory").clone();
    }
    if s(&shape).ends_with(".Flex") {
        ocpus = or_val(&ocpus, &json!(1)).clone();
        memory = or_val(&memory, &json!(6)).clone();
    }
    json!({"shape":shape,"ocpus":ocpus,"memory":memory,
           "call":{"get_source":true}})
}

fn oldest_out(oldest: &Value) -> Value {
    if !oldest.is_object() || obj(oldest).is_empty() {
        return Value::Null;
    }
    json!({
        "id": or_val(get(oldest,"id"), get(oldest,"backupId")),
        "name": or_val(get(oldest,"name"),
                       or_val(get(oldest,"displayName"), get(oldest,"display-name"))),
        "time_created": or_val(get(oldest,"time_created"),
                               or_val(get(oldest,"timeCreated"), get(oldest,"time-created"))),
    })
}

fn op_boot_quota_route(inp: &Value) -> Value {
    let stage = s(get(inp, "error_stage")).to_string();
    if stage == "resolve_value" || stage == "resolve_oci" {
        return err_route(&stage, get(inp, "error_text"));
    }
    let prof = prof_of(inp);
    let key = vec![prof.clone(), get(inp, "region").clone(), json!("quota")];
    if let Some(cached) = cache_lookup(get(inp, "cache"), &key, get(inp, "refresh"), get(inp, "now")) {
        return json!({"status":200,"body":cached,"cached":true,
                      "cache_key":key,"call":{"resolve":true}});
    }
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    let paid = truthy(get(inp, "paid"));
    let body = json!({"ok":true,"profile":prof,"paid":paid,
                      "count":get(inp,"count"),
                      "limit":if paid { Value::Null } else { get(inp,"limit").clone() },
                      "full":if paid { false } else { truthy(get(inp,"full")) },
                      "oldest":oldest_out(get(inp,"oldest"))});
    let (cache, expires) = cache_store(get(inp, "cache"), &key, &body, get(inp, "now"));
    json!({"status":200,"body":body,"cached":false,"cache_key":key,
           "cache_put":true,"expires":expires,"cache":cache,
           "call":{"resolve":true,"paid":true,"check":true}})
}

fn op_set_paid_route(inp: &Value) -> Value {
    let prof = prof_of(inp);
    let stage = s(get(inp, "error_stage")).to_string();
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    let body = get(inp, "body");
    let paid = if body.get("paid").is_some() {
        get(body, "paid").clone()
    } else {
        get(inp, "paid").clone()
    };
    json!({"status":200,
           "body":{"ok":true,"profile":prof,"paid":truthy(&paid)},
           "call":{"resolve":true,"set_paid":truthy(&paid)},
           "clear":[prof]})
}

fn op_delete_backup_batch_route(inp: &Value) -> Value {
    let body = get(inp, "body");
    let ids = if body.get("ids").is_some() {
        get(body, "ids").clone()
    } else {
        get(inp, "ids").clone()
    };
    if !truthy(&ids) {
        return err(400, "未选择要删除的备份".into());
    }
    let stage = s(get(inp, "error_stage")).to_string();
    if ["resolve_value", "resolve_oci", "value", "oci"].contains(&stage.as_str()) {
        return err_route(&stage, get(inp, "error_text"));
    }
    let results = get(inp, "results");
    let mut deleted: Vec<Value> = Vec::new();
    let mut failed: Vec<Value> = Vec::new();
    for bid in arr(&ids) {
        let r = if bid.is_string() {
            get(results, s(&bid)).clone()
        } else {
            json!({})
        };
        if get(&r, "ok") == &json!(false) || truthy(get(&r, "error")) {
            let mut msg = get(&r, "sanitized").clone();
            if msg.is_null() {
                msg = get(inp, "sanitized").clone();
            }
            if msg.is_null() {
                msg = json!(py_str(get(&r, "error")));
            }
            failed.push(json!({"id":bid,"error":msg}));
        } else {
            deleted.push(bid);
        }
    }
    let prof = prof_of(inp);
    let clear = if deleted.is_empty() {
        json!([])
    } else {
        json!([prof])
    };
    json!({"status":200,
           "body":{"ok":true,"deleted":deleted,"failed":failed},
           "call":{"resolve":true,"delete":arr(&ids)},
           "clear":clear})
}

fn op_list_backups_route(inp: &Value) -> Value {
    let stage = s(get(inp, "error_stage")).to_string();
    if stage == "resolve_value" || stage == "resolve_oci" {
        return err_route(&stage, get(inp, "error_text"));
    }
    let prof = prof_of(inp);
    let key = vec![prof.clone(), get(inp, "region").clone(), json!("list")];
    if let Some(cached) = cache_lookup(get(inp, "cache"), &key, get(inp, "refresh"), get(inp, "now")) {
        return json!({"status":200,"body":cached,"cached":true,
                      "cache_key":key,"call":{"resolve":true}});
    }
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    let backups: Vec<Value> = arr(get(inp, "backups"))
        .iter()
        .map(|b| format_backup_val(b))
        .collect();
    let body = json!({"ok":true,"profile":prof,"backups":backups});
    let (cache, expires) = cache_store(get(inp, "cache"), &key, &body, get(inp, "now"));
    json!({"status":200,"body":body,"cached":false,"cache_key":key,
           "cache_put":true,"expires":expires,"cache":cache,
           "call":{"resolve":true,"list":true}})
}

fn op_create_backup_route(inp: &Value) -> Value {
    let stage = s(get(inp, "error_stage")).to_string();
    if ["validate_value", "validate_oci", "resolve_value", "resolve_oci"]
        .contains(&stage.as_str())
    {
        return err_route(&stage, get(inp, "error_text"));
    }
    let body = get(inp, "body").clone();
    let prof = prof_of(inp);
    let btype = or_val(
        get(inp, "validated_type"),
        or_val(get(&body, "type"), &json!("FULL")),
    )
    .clone();
    let paid = truthy(get(inp, "paid"));
    let mut call = json!({"validate":true,"resolve":true,"paid":true});
    let mut deleted = Value::Null;
    if !paid {
        call["quota"] = json!(true);
        if truthy(get(inp, "full")) {
            if btype != json!("FULL") {
                return err(
                    400,
                    format!(
                        "免费备份已满 {}/{} 个，增量备份不能自动删最早备份（会断链），请先手动删除不用的备份再创建。",
                        py_str(get(inp, "count")),
                        py_str(get(inp, "limit"))
                    ),
                );
            }
            let oldest = oldest_out(get(inp, "oldest"));
            if oldest.is_null() {
                return err(400, "免费备份已满，但未找到可删除的最早备份，请手动清理。".into());
            }
            call["delete_oldest"] = get(&oldest, "id").clone();
            deleted = json!({"id":get(&oldest,"id"),"name":get(&oldest,"name")});
            call["retry_create"] = json!(true);
        }
    }
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    call["create"] = json!({"volume":or_val(get(&body,"volume"), get(inp,"volume")),
                            "display":get(&body,"display"),
                            "type":btype,
                            "delete":truthy(get(&body,"delete"))});
    let mut out = json!({"ok":true,"profile":prof,
                         "backup":format_backup_val(get(inp,"backup"))});
    if !deleted.is_null() {
        out["deleted"] = deleted;
    }
    json!({"status":200,"body":out,"call":call,"clear":[prof]})
}

fn op_delete_backup_route(inp: &Value) -> Value {
    let body = get(inp, "body");
    let confirm = truthy(get(inp, "confirm")) || truthy(get(body, "confirm"));
    if !confirm {
        return err(
            400,
            "删除备份需要确认：请传 confirm=true（query 参数 ?confirm=true，或 DELETE 请求体 {\"confirm\": true}）".into(),
        );
    }
    let stage = s(get(inp, "error_stage")).to_string();
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    let prof = prof_of(inp);
    json!({"status":200,
           "body":{"ok":true,"backup_id":get(inp,"id")},
           "call":{"resolve":true,"delete":get(inp,"id")},
           "clear":[prof]})
}

fn op_restore_backup_route(inp: &Value) -> Value {
    let body = get(inp, "body").clone();
    if !truthy(get(&body, "confirm")) && !truthy(get(inp, "confirm")) {
        return err(400, "从备份恢复需要确认：请求体须含 confirm=true".into());
    }
    let stage = s(get(inp, "error_stage")).to_string();
    if ["resolve_value", "resolve_oci", "get_value", "get_oci"].contains(&stage.as_str()) {
        return err_route(&stage, get(inp, "error_text"));
    }
    let (mut shape, mut ocpus, mut memory) = shape_parts(get(inp, "shape_tuple"));
    if shape.is_null() {
        shape = get(&body, "shape").clone();
    }
    if ocpus.is_null() {
        ocpus = get(&body, "ocpus").clone();
    }
    if memory.is_null() {
        memory = get(&body, "memory").clone();
    }
    if shape == json!(A1_SHAPE) && truthy(get(inp, "cap_error")) {
        return err(400, py_str(get(inp, "cap_error")));
    }
    let backup = get(inp, "backup").clone();
    let boot = or_val(
        get(&backup, "sizeInGBs"),
        or_val(get(&backup, "size-in-gbs"), &json!(47)),
    )
    .clone();
    let mut can_ok = get(inp, "can_ok").clone();
    if can_ok.is_null() {
        can_ok = json!(true);
    }
    if !truthy(&can_ok) {
        return err(
            400,
            format!("配额预检不通过：{}", py_str(get(inp, "can_reason"))),
        );
    }
    let defaults = get(inp, "defaults").clone();
    let ad = or_val(get(&body, "availability_domain"), get(&defaults, "ad")).clone();
    let subnet = or_val(get(&body, "subnet_id"), get(&defaults, "subnet")).clone();
    let mut keys = or_val(get(&body, "keys"), get(&defaults, "keys")).clone();
    if !truthy(&ad) || ad == json!(AD_PLACEHOLDER) {
        return err(
            400,
            "未配置可用域：请在请求里传 availability_domain，或在部署环境变量 MBOT_PLAN_AD 里配置。".into(),
        );
    }
    if !truthy(&subnet) || subnet == json!(SUBNET_PLACEHOLDER) {
        return err(
            400,
            "未配置子网：请在请求里传 subnet_id，或在部署环境变量 MBOT_PLAN_SUBNET_ID 里配置。".into(),
        );
    }
    if !truthy(&keys) || keys == json!(KEYS_PLACEHOLDER) {
        keys = json!("");
    }
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    let display = or_val(
        get(&body, "display"),
        or_val(
            get(&backup, "displayName"),
            or_val(get(&backup, "display-name"), &json!("backup-restored")),
        ),
    )
    .clone();
    let prof = prof_of(inp);
    let result = get(inp, "result").clone();
    let assign = if body.get("assign").is_some() {
        get(&body, "assign").clone()
    } else {
        json!(true)
    };
    json!({"status":200,
           "body":{"ok":true,
                   "instance":get(&result,"instance"),
                   "boot_volume":or_val(get(&result,"boot_volume"), get(&result,"bootVolumeId")),
                   "shape":shape,"ocpus":ocpus,"memory":memory},
           "call":{"resolve":true,"get":get(inp,"id"),"shape":true,
                   "can_launch":{"shape":shape,
                                 "ocpus":or_val(&ocpus,&json!(0)),
                                 "memory":or_val(&memory,&json!(0)),
                                 "count":1,"boot_gb":boot},
                   "restore":{"backup":get(inp,"id"),"display":display,
                              "shape":shape,"ocpus":ocpus,"memory":memory,
                              "availability_domain":ad,"subnet_id":subnet,
                              "keys":keys,"assign":assign}},
           "clear":[{"instance":prof,"volumes":prof},"cloudreport",{"quota":prof}]})
}

fn op_boot_body_defaults(_inp: &Value) -> Value {
    json!({
        "create":{"volume":{"required":true},"display":null,"type":"FULL","delete":false},
        "paid":{"paid":{"required":true}},
        "batch":{"ids":{"required":true}},
        "restore":{"display":null,"shape":null,"ocpus":null,"memory":null,
                   "availability_domain":null,"subnet_id":null,"keys":null,
                   "assign":true,"confirm":false},
        "delete":{"confirm":false}
    })
}

fn op_boot_constants(_inp: &Value) -> Value {
    json!({
        "ttl":30,
        "placeholders":{"ad":AD_PLACEHOLDER,"subnet":SUBNET_PLACEHOLDER,"keys":KEYS_PLACEHOLDER},
        "auto_shape":{"shape":A1_SHAPE,"ocpus":1,"memory":6},
        "boot_gb_default":47,
        "fixed_before_param":["quota","paid","delete-batch"],
        "routes":[
            {"name":"quota","method":"GET","path":"/api/boot-backups/quota"},
            {"name":"paid","method":"POST","path":"/api/boot-backups/paid"},
            {"name":"delete-batch","method":"POST","path":"/api/boot-backups/delete-batch"},
            {"name":"list","method":"GET","path":"/api/boot-backups"},
            {"name":"create","method":"POST","path":"/api/boot-backups"},
            {"name":"delete","method":"DELETE","path":"/api/boot-backups/{backup_id}"},
            {"name":"restore","method":"POST","path":"/api/boot-backups/{backup_id}/restore"}
        ]
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "clear_boot_cache" => op_clear_boot_cache(inp),
        "format_backup" => op_format_backup(inp),
        "fmt_backup_time" => op_fmt_backup_time(inp),
        "resolve_restore_shape" => op_resolve_restore_shape(inp),
        "boot_quota_route" => op_boot_quota_route(inp),
        "set_paid_route" => op_set_paid_route(inp),
        "delete_backup_batch_route" => op_delete_backup_batch_route(inp),
        "list_backups_route" => op_list_backups_route(inp),
        "create_backup_route" => op_create_backup_route(inp),
        "delete_backup_route" => op_delete_backup_route(inp),
        "restore_backup_route" => op_restore_backup_route(inp),
        "boot_body_defaults" => op_boot_body_defaults(inp),
        "boot_constants" => op_boot_constants(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!(
        "{}",
        json!({"schema_version":1,"ok":false,
               "error":{"code":code,"message":msg}})
    );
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
    if !inp.is_object() {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!(
            "{}",
            json!({"schema_version":1,"ok":true,"result":result})
        ),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_format_and_time() {
        let r = dispatch(
            "format_backup",
            &json!({"backup":{"id":"b1","display-name":"n","size-in-gbs":47,
                              "type":"FULL","source-type":"BOOT"}}),
        )
        .unwrap();
        assert_eq!(r["backupId"], json!("b1"));
        assert_eq!(r["type"], json!("FULL"));
        let t = dispatch("fmt_backup_time", &json!({"value":"2026-12-25T18:30:00Z"})).unwrap();
        assert_eq!(t, json!("2026-12-25 18:30"));
    }
    #[test]
    fn t_shape() {
        let r = dispatch("resolve_restore_shape", &json!({"body_shape":"auto"})).unwrap();
        assert_eq!(r["shape"], json!(A1_SHAPE));
        let r = dispatch(
            "resolve_restore_shape",
            &json!({"body_shape":"VM.Standard.E2.1.Micro","ocpus":1}),
        )
        .unwrap();
        assert_eq!(r["ocpus"], Value::Null);
    }
    #[test]
    fn t_create_full_incremental() {
        let r = dispatch(
            "create_backup_route",
            &json!({"body":{"volume":"v1","type":"INCREMENTAL"},
                    "full":true,"count":5,"limit":5}),
        )
        .unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn t_constants() {
        let r = dispatch("boot_constants", &json!({})).unwrap();
        assert_eq!(r["routes"].as_array().unwrap().len(), 7);
        assert_eq!(r["ttl"], json!(30));
    }
}
