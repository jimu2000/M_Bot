//! Batch69 pure-logic core: web/routes/rescue (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const ACTIONS: [&str; 5] = ["start", "restore", "delete_volume", "terminate", "rebuild_from_backup"];
const AD_PH: &str = "xxxx:AP-SINGAPORE-1-AD-1";
const SUBNET_PH: &str = "ocid1.subnet.oc1..xxxxxxxx";
const KEYS_PH: &str = "/path/to/keys.pub";
const COST_NOTE: &str = "新实例有新的 OCID 与新的公网 IP（旧 IP 不继承），旧实例无法复活，终止旧实例前请确认数据已迁移。";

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
fn obj(v: &Value) -> Map<String, Value> { v.as_object().cloned().unwrap_or_default() }
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }


fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn err_route(stage: &Value, text: &Value) -> Value {
    let st = s(stage);
    if st.ends_with("_oci") {
        json!({"status":502,"body":{"ok":false,"error":format!("<oci_error:{}>", s(text))}})
    } else {
        json!({"status":400,"body":{"ok":false,"error":text.clone()}})
    }
}
fn bad(msg: &str) -> Value { json!({"status":400,"body":{"ok":false,"error":msg}}) }
fn merge_ok(result: &Value) -> Value {
    let mut m = Map::new();
    m.insert("ok".into(), json!(true));
    for (k, v) in obj(result) { m.insert(k, v); }
    m.insert("ok".into(), json!(true));
    Value::Object(m)
}
fn prof(inp: &Value) -> Value {
    let p = get(inp, "profile");
    if truthy(p) { p.clone() } else { get(inp, "default_profile").clone() }
}

fn format_orphan_val(o: &Value) -> Value {
    let src = if get(o, "source-backup-id").is_null() && o.get("source-backup-id").is_none() {
        get(o, "sourceBackupId").clone()
    } else { get(o, "source-backup-id").clone() };
    json!({
        "volumeId": get(o,"id"), "displayName": get(o,"display-name"),
        "sizeInGBs": get(o,"size-in-gbs"), "lifecycleState": get(o,"lifecycle-state"),
        "availabilityDomain": get(o,"availability-domain"), "sourceBackupId": src,
        "id": get(o,"id"), "display-name": get(o,"display-name"),
        "size-in-gbs": get(o,"size-in-gbs"), "lifecycle-state": get(o,"lifecycle-state"),
        "availability-domain": get(o,"availability-domain")
    })
}

fn op_format_orphan(inp: &Value) -> Value { format_orphan_val(get(inp, "orphan")) }

fn op_preflight(inp: &Value) -> Value {
    let q = get(inp, "query");
    if !truthy(get(q, "instance_id")) { return bad("缺少 instance_id"); }
    let action = get(q, "action");
    if !ACTIONS.contains(&s(action)) {
        let a = match action { Value::String(t) => t.clone(), Value::Null => "None".into(),
            Value::Bool(true) => "True".into(), Value::Bool(false) => "False".into(),
            other => other.to_string() };
        return bad(&format!("未知操作：{}，可选：start、restore、delete_volume、terminate、rebuild_from_backup", a));
    }
    if truthy(get(inp, "error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    json!({"status":200,"body":merge_ok(get(inp,"result")),
           "call":{"instance_id":get(q,"instance_id"),"action":action}})
}

fn op_safe_restore(inp: &Value) -> Value {
    let body = get(inp, "body");
    if !truthy(get(body, "confirm")) { return bad("安全恢复需要确认：请求体须含 confirm=true"); }
    if truthy(get(inp, "error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    let p = prof(inp);
    json!({"status":200,"body":merge_ok(get(inp,"result")),
           "call":{"instance_id":get(body,"instance_id"),"backup_id":get(body,"backup_id"),
                   "allow":truthy(get(body,"allow"))},
           "clear":[["volumes",p.clone()],["quota",p]]})
}

fn op_diskless_plan(inp: &Value) -> Value {
    if truthy(get(inp, "error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    json!({"status":200,"body":merge_ok(get(inp,"plan")),
           "call":{"instance_id":get(inp,"instance_id")}})
}

fn pick(body_v: &Value, tuple_v: Option<&Value>, def_v: &Value) -> Value {
    if !body_v.is_null() { return body_v.clone(); }
    if let Some(t) = tuple_v { return t.clone(); }
    def_v.clone()
}

fn op_diskless_rebuild(inp: &Value) -> Value {
    let body = get(inp, "body");
    if !truthy(get(body, "confirm")) { return bad("从备份新建实例需要确认：请求体须含 confirm=true"); }
    let defaults = get(inp, "defaults");
    let backup = get(inp, "backup");
    let ad = if truthy(get(body,"availability_domain")) { get(body,"availability_domain").clone() } else { get(defaults,"ad").clone() };
    let subnet = if truthy(get(body,"subnet_id")) { get(body,"subnet_id").clone() } else { get(defaults,"subnet").clone() };
    let mut keys = if truthy(get(body,"ssh_keys_file")) { get(body,"ssh_keys_file").clone() } else { get(defaults,"keys").clone() };
    if !truthy(&ad) || s(&ad) == AD_PH {
        return bad("未配置可用域：请在请求里传 availability_domain，或在部署环境变量 MBOT_PLAN_AD 里配置。");
    }
    if !truthy(&subnet) || s(&subnet) == SUBNET_PH {
        return bad("未配置子网：请在请求里传 subnet_id，或在部署环境变量 MBOT_PLAN_SUBNET_ID 里配置。");
    }
    if !truthy(&keys) || s(&keys) == KEYS_PH { keys = json!(""); }
    let tuple = get(inp, "shape_tuple").as_array().cloned().unwrap_or_default();
    let shape = if truthy(get(body,"shape")) { get(body,"shape").clone() }
        else if !tuple.is_empty() && truthy(&tuple[0]) { tuple[0].clone() }
        else { get(defaults,"shape").clone() };
    let ocpus = pick(get(body,"ocpus"), tuple.get(1), get(defaults,"ocpus"));
    let memory = pick(get(body,"memory_gb"), tuple.get(2), get(defaults,"memory"));
    let display = if truthy(get(body,"display_name")) { get(body,"display_name").clone() }
        else if truthy(get(backup,"display-name")) { get(backup,"display-name").clone() }
        else { json!("backup-rescued") };
    if truthy(get(inp, "error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    let p = prof(inp);
    let result = get(inp, "result");
    let assign = if body.get("assign_public_ip").is_some() { get(body,"assign_public_ip").clone() } else { json!(true) };
    json!({"status":200,
        "body":{"ok":true,"instance":get(result,"instance"),"boot_volume":get(result,"boot_volume"),
                "shape":if result.get("shape").is_some(){get(result,"shape").clone()}else{shape.clone()},
                "ocpus":if result.get("ocpus").is_some(){get(result,"ocpus").clone()}else{ocpus.clone()},
                "memory_gb":if result.get("memory_gb").is_some(){get(result,"memory_gb").clone()}else{memory.clone()},
                "cost_note":COST_NOTE},
        "call":{"backup_id":get(body,"backup_id"),"display_name":display,"shape":shape,
                "ocpus":ocpus,"memory_gb":memory,"availability_domain":ad,"subnet_id":subnet,
                "ssh_keys_file":keys,"assign_public_ip":assign},
        "clear":[["instance",p.clone()],["volumes",p.clone()],["quota",p]]})
}

fn op_orphans(inp: &Value) -> Value {
    if truthy(get(inp, "error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    let found = get(inp,"found").as_array().cloned().unwrap_or_default();
    let orphans: Vec<Value> = found.iter().map(|o| format_orphan_val(o)).collect();
    json!({"status":200,"body":{"ok":true,"profile":prof(inp),"orphans":orphans,
           "total_gb":get(inp,"total_gb"),"count":orphans.len()}})
}

fn delete_common(inp: &Value, msg: &str, guarded: bool) -> Value {
    let body = get(inp, "body");
    let confirm = body.is_object() && truthy(get(body, "confirm"));
    let allow = if guarded { json!(body.is_object() && truthy(get(body,"allow"))) }
        else { get(body, "allow").clone() };
    if !confirm { return bad(msg); }
    if truthy(get(inp, "error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    let p = prof(inp);
    let mut m = Map::new();
    m.insert("ok".into(), json!(true));
    m.insert("volume_id".into(), get(inp,"volume_id").clone());
    for (k,v) in obj(get(inp,"result")) { m.insert(k,v); }
    m.insert("ok".into(), json!(true));
    m.insert("volume_id".into(), get(inp,"volume_id").clone());
    json!({"status":200,"body":Value::Object(m),
           "call":{"volume_id":get(inp,"volume_id"),"confirm":true,"allow":allow},
           "clear":[["volumes",p.clone()],["quota",p]]})
}

fn op_delete_check(inp: &Value) -> Value {
    if truthy(get(inp, "error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    let mut m = Map::new();
    m.insert("ok".into(), json!(true));
    m.insert("volume_id".into(), get(inp,"volume_id").clone());
    for (k,v) in obj(get(inp,"result")) { m.insert(k,v); }
    m.insert("ok".into(), json!(true));
    m.insert("volume_id".into(), get(inp,"volume_id").clone());
    json!({"status":200,"body":Value::Object(m),"call":{"volume_id":get(inp,"volume_id")}})
}

fn op_netboot(inp: &Value) -> Value {
    if !truthy(get(inp,"instance_id")) { return bad("缺少 instance_id"); }
    json!({"status":200,"body":merge_ok(get(inp,"guide")),
           "call":{"instance_id":get(inp,"instance_id"),"region":get(inp,"region"),"tftp":get(inp,"tftp")}})
}

fn op_sftp_body(inp: &Value) -> Value {
    if truthy(get(inp,"validation_error")) {
        return json!({"status":422,"body":{"ok":false,"error":format!("请求参数错误：body: {}", py_str(get(inp,"validation_error")))}});
    }
    let raw = get(inp,"raw");
    if let Value::String(t) = raw { if t.trim().is_empty() { return json!({"status":200,"body":{}}); } }
    let mut parsed = get(inp,"parsed").clone();
    if let Value::String(t) = &parsed {
        if t.trim().is_empty() { return json!({"status":200,"body":{}}); }
        parsed = get(inp,"second").clone();
    }
    if !parsed.is_object() {
        return json!({"status":422,"body":{"ok":false,"error":"请求参数错误：body 须为对象"}});
    }
    json!({"status":200,"body":parsed})
}

fn op_sftp_start(inp: &Value) -> Value {
    let body = get(inp,"body");
    if !truthy(get(body,"instance_id")) { return bad("请先选一台待救实例"); }
    let stage = get(inp,"error_stage");
    if truthy(stage) {
        if s(stage).ends_with("_other") {
            return json!({"status":502,"body":{"ok":false,"error":format!("SFTP 启动失败：{}", py_str(get(inp,"error_text")))}});
        }
        return err_route(stage, get(inp,"error_text"));
    }
    json!({"status":200,"body":merge_ok(get(inp,"result")),
           "call":{"instance_id":get(body,"instance_id"),"arch":get(body,"arch"),
                   "profile":get(inp,"profile"),"region":get(inp,"region")}})
}

fn op_list_consoles(inp: &Value) -> Value {
    if truthy(get(inp,"error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    json!({"status":200,"body":{"ok":true,"connections":get(inp,"connections")},
           "call":{"instance_id":get(inp,"instance_id")}})
}

fn op_create_console(inp: &Value) -> Value {
    let body = get(inp,"body");
    if !truthy(get(body,"confirm")) { return bad("创建控制台连接需要确认：请求体须含 confirm=true"); }
    if truthy(get(inp,"error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    json!({"status":200,"body":{"ok":true,"connection":get(inp,"connection")},
           "call":{"instance_id":get(body,"instance_id"),"ssh_key_file":get(body,"ssh_key_file")}})
}

fn op_delete_console(inp: &Value) -> Value {
    if truthy(get(inp,"error_stage")) { return err_route(get(inp,"error_stage"), get(inp,"error_text")); }
    json!({"status":200,"body":{"ok":true,"connection_id":get(inp,"connection_id")},
           "call":{"connection_id":get(inp,"connection_id")}})
}

fn op_defaults(_inp: &Value) -> Value {
    json!({
        "safe_restore":{"instance_id":null,"backup_id":null,"confirm":false,"allow":false,"required":["instance_id","backup_id"]},
        "rebuild":{"backup_id":null,"display_name":null,"shape":null,"ocpus":null,"memory_gb":null,
                   "availability_domain":null,"subnet_id":null,"ssh_keys_file":null,
                   "assign_public_ip":true,"confirm":false,"required":["backup_id"]},
        "delete":{"confirm":false,"allow":false},
        "console":{"instance_id":null,"ssh_key_file":null,"confirm":false,"required":["instance_id"]},
        "sftp":{"instance_id":null,"arch":null}
    })
}

fn op_constants(_inp: &Value) -> Value {
    json!({
        "actions": ACTIONS,
        "placeholders":{"ad":AD_PH,"subnet":SUBNET_PH,"keys":KEYS_PH},
        "cost_note": COST_NOTE,
        "routes":[
            {"method":"GET","path":"/api/rescue/preflight"},
            {"method":"POST","path":"/api/rescue/safe-restore"},
            {"method":"GET","path":"/api/rescue/diskless-plan"},
            {"method":"POST","path":"/api/rescue/diskless-rebuild"},
            {"method":"GET","path":"/api/rescue/orphans"},
            {"method":"DELETE","path":"/api/rescue/orphans/{volume_id}"},
            {"method":"DELETE","path":"/api/rescue/volumes/{volume_id}"},
            {"method":"GET","path":"/api/rescue/volumes/{volume_id}/delete-check"},
            {"method":"GET","path":"/api/rescue/netboot"},
            {"method":"POST","path":"/api/rescue/sftp/start"},
            {"method":"GET","path":"/api/rescue/consoles"},
            {"method":"POST","path":"/api/rescue/consoles"},
            {"method":"DELETE","path":"/api/rescue/consoles/{connection_id}"}
        ],
        "fixed_before_param": true
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "format_orphan" => op_format_orphan(inp),
        "preflight_route" => op_preflight(inp),
        "safe_restore_route" => op_safe_restore(inp),
        "diskless_plan_route" => op_diskless_plan(inp),
        "diskless_rebuild_route" => op_diskless_rebuild(inp),
        "orphans_route" => op_orphans(inp),
        "delete_orphan_route" => delete_common(inp, "删除孤儿盘需要确认：请求体须含 confirm=true", true),
        "delete_volume_route" => delete_common(inp, "删除启动盘需要确认：请求体须含 confirm=true", false),
        "delete_check_route" => op_delete_check(inp),
        "netboot_route" => op_netboot(inp),
        "sftp_body_parse" => op_sftp_body(inp),
        "sftp_start_route" => op_sftp_start(inp),
        "list_consoles_route" => op_list_consoles(inp),
        "create_console_route" => op_create_console(inp),
        "delete_console_route" => op_delete_console(inp),
        "rescue_body_defaults" => op_defaults(inp),
        "rescue_constants" => op_constants(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":code,"message":msg}}));
    std::process::exit(1);
}

fn main() {
    let mut text = String::new();
    if std::io::stdin().read_to_string(&mut text).is_err() { fail("bad_json", "read failed"); }
    if text.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if get(&req, "schema_version") != &json!(1) { fail("bad_schema_version", "schema_version must be 1"); }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() { fail("bad_input", "input must be object"); }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"schema_version":1,"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_format() {
        let r = dispatch("format_orphan", &json!({"orphan":{"id":"v1","display-name":"d"}})).unwrap();
        assert_eq!(r["volumeId"], json!("v1"));
    }
    #[test]
    fn t_preflight() {
        let r = dispatch("preflight_route", &json!({"query":{"instance_id":"i","action":"bogus"}})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn t_rebuild_placeholder() {
        let r = dispatch("diskless_rebuild_route", &json!({"body":{"confirm":true},"defaults":{"ad":"xxxx:AP-SINGAPORE-1-AD-1"}})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn t_constants() {
        let r = dispatch("rescue_constants", &json!({})).unwrap();
        assert_eq!(r["routes"].as_array().unwrap().len(), 13);
    }
}
