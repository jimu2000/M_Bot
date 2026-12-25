// Batch80 pure logic core: web/routes/instances last (VERSION 3.42).
// stdin/stdout JSON only; no network/file/env/time. Synthetic inputs only.
use serde_json::{json, Map, Value};
use std::io::{self, Read};

fn g<'a>(v: &'a Value, k: &str) -> &'a Value {
    static NULL: Value = Value::Null;
    v.get(k).unwrap_or(&NULL)
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn fmtv(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else {
                let f = n.as_f64().unwrap_or(0.0);
                if f.fract() == 0.0 && f.is_finite() { format!("{:.1}", f) }
                else { format!("{}", f) }
            }
        }
        _ => v.to_string(),
    }
}
fn strip(v: &Value) -> Value {
    if let Some(s) = v.as_str() { json!(s.trim()) } else { v.clone() }
}
fn upper(v: &Value) -> String {
    v.as_str().map(|s| s.to_uppercase()).unwrap_or_default()
}
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn route(status: i64, body: Value, call: Option<Value>, clear: Option<Value>) -> Value {
    let mut m = Map::new();
    m.insert("status".into(), json!(status));
    m.insert("body".into(), body);
    if let Some(c) = call { m.insert("call".into(), c); }
    if let Some(c) = clear { m.insert("clear".into(), c); }
    Value::Object(m)
}
fn err(status: i64, msg: &str, call: Option<Value>, clear: Option<Value>,
       extra: Option<Map<String, Value>>) -> Value {
    let mut body = Map::new();
    body.insert("ok".into(), json!(false));
    body.insert("error".into(), json!(msg));
    if let Some(e) = extra { for (k, v) in e { body.insert(k, v); } }
    route(status, Value::Object(body), call, clear)
}
fn calls(list: Vec<String>) -> Value {
    Value::Array(list.into_iter().map(|s| json!(s)).collect())
}
fn stage_err(inp: &Value, call: Option<Value>, clear: Option<Value>) -> Option<Value> {
    let stage = g(inp, "error_stage").as_str().unwrap_or("");
    let text = g(inp, "error_text").as_str().filter(|s| !s.is_empty());
    match stage {
        "value" => Some(err(400, text.unwrap_or("参数错误"), call, clear, None)),
        "oci" => Some(err(502, &match text {
            Some(t) => format!("OCI 错误：{}", t), None => "OCI 错误".into(),
        }, call, clear, None)),
        "remote" => Some(err(502, text.unwrap_or("远程执行失败"), call, clear, None)),
        "watchdog" => Some(err(400, text.unwrap_or("看门狗操作失败"), call, clear, None)),
        _ => None,
    }
}
fn unwrap(data: &Value) -> Value {
    if data.is_object() && data.get("data").is_some() {
        let d = g(data, "data");
        if truthy(d) { d.clone() } else { json!({}) }
    } else if truthy(data) { data.clone() } else { json!({}) }
}
fn tail4(iid: &Value) -> String {
    if !truthy(iid) { return String::new(); }
    let s = fmtv(iid);
    let chars: Vec<char> = s.chars().collect();
    let start = chars.len().saturating_sub(4);
    chars[start..].iter().collect()
}
fn detail_name(inp: &Value) -> String {
    if truthy(g(inp, "detail_error")) { return tail4(g(inp, "id")); }
    let d = unwrap(g(inp, "detail"));
    if d.is_object() {
        for k in ["display_name", "displayName", "name"] {
            if truthy(g(&d, k)) { return fmtv(g(&d, k)); }
        }
    }
    tail4(g(inp, "id"))
}
fn volume_of(att: &Value) -> Value {
    if att.is_object() {
        for k in ["volume_id", "boot_volume_id", "volumeId", "id"] {
            if truthy(g(att, k)) { return g(att, k).clone(); }
        }
        return att.clone();
    }
    att.clone()
}
fn state_of(item: &Value) -> String {
    if item.is_object() {
        for k in ["lifecycle_state", "lifecycleState", "state"] {
            if truthy(g(item, k)) { return upper(g(item, k)); }
        }
    }
    String::new()
}

fn boot_backups_route(inp: &Value) -> Value {
    let mut call = vec!["resolve".to_string(), "attachment".to_string()];
    let att = g(inp, "attachment");
    if att.is_null() {
        return err(400, "找不到该实例当前挂载的启动盘", Some(calls(call)), None, None);
    }
    let volume = volume_of(att);
    call.push(format!("volume:{}", fmtv(&volume)));
    call.push("list_backups".into());
    if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    let backups: Vec<Value> = g(inp, "backups").as_array().cloned().unwrap_or_default();
    let include_all = truthy(g(inp, "include_all"));
    let result: Vec<Value> = if include_all { backups.clone() } else {
        backups.iter().filter(|b| state_of(b) == "AVAILABLE").cloned().collect()
    };
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    body.insert("volume".into(), volume);
    body.insert("backups".into(), Value::Array(result.clone()));
    if !include_all && result.is_empty() {
        call.push("list_all_backups".into());
        let count = if truthy(g(inp, "all_error")) { 0 } else {
            let allb: Vec<Value> = match g(inp, "all_backups").as_array() {
                Some(a) => a.clone(), None => backups.clone(),
            };
            allb.iter().filter(|b| state_of(b) == "AVAILABLE").count()
        };
        body.insert("all_available_count".into(), json!(count));
    }
    route(200, Value::Object(body), Some(calls(call)), None)
}

fn create_boot_backup_route(inp: &Value) -> Value {
    let body_in = obj(g(inp, "body"));
    let btype = {
        let t = body_in.get("type").cloned().unwrap_or(Value::Null);
        if truthy(&t) { t } else if truthy(g(inp, "type")) {
            g(inp, "type").clone()
        } else { json!("FULL") }
    };
    let mut call = vec![format!("validate_type:{}", fmtv(&btype))];
    if truthy(g(inp, "type_error")) {
        let te = g(inp, "type_error");
        let msg = if let Some(s) = te.as_str() { s.to_string() }
            else { format!("备份类型无效：{}", fmtv(&btype)) };
        return err(400, &msg, Some(calls(call)), None, None);
    }
    let display = {
        let d = body_in.get("display_name").cloned().unwrap_or(Value::Null);
        let d = if truthy(&d) { d } else {
            body_in.get("display").cloned().unwrap_or(Value::Null)
        };
        if truthy(&d) { d } else { Value::Null }
    };
    let prof = if truthy(g(inp, "profile")) { g(inp, "profile").clone() }
        else { g(inp, "default").clone() };
    call.push("resolve".into());
    call.push("attachment".into());
    let att = g(inp, "attachment");
    if att.is_null() {
        return err(400, "找不到该实例当前挂载的启动盘", Some(calls(call)), None, None);
    }
    let volume = volume_of(att);
    let paid = truthy(g(inp, "paid"));
    let quota = obj(g(inp, "quota"));
    let count = match quota.get("count") {
        Some(v) if !v.is_null() => v.clone(), _ => json!(0),
    };
    let limit = match quota.get("limit") {
        Some(v) if !v.is_null() => v.clone(), _ => json!(5),
    };
    call.push("paid_check".into());
    if !paid {
        call.push("quota_check".into());
        let cf = count.as_f64(); let lf = limit.as_f64();
        let full = truthy(quota.get("full").unwrap_or(&Value::Null))
            || matches!((cf, lf), (Some(c), Some(l)) if l > 0.0 && c >= l);
        if full {
            let mut extra = Map::new();
            extra.insert("full".into(), json!(true));
            extra.insert("count".into(), count.clone());
            extra.insert("limit".into(), limit.clone());
            return err(409, &format!("备份已满 {}/{} 个（免费额度），请先删除旧备份再创建。",
                fmtv(&count), fmtv(&limit)), Some(calls(call)), None, Some(extra));
        }
    }
    call.push(format!("create_backup:{}:{}:{}", fmtv(&volume),
        fmtv(&display), fmtv(&btype)));
    if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    let backup = if g(inp, "backup").is_null() {
        json!({"volume_id": volume, "display_name": display, "type": btype})
    } else { g(inp, "backup").clone() };
    let chat = g(inp, "chat");
    if !chat.is_null() {
        let name = detail_name(inp);
        let bid = if backup.is_object() {
            if truthy(g(&backup, "id")) { g(&backup, "id").clone() }
            else { g(&backup, "backup_id").clone() }
        } else { Value::Null };
        let bname = if backup.is_object() {
            let mut n = Value::Null;
            for k in ["display_name", "displayName", "name"] {
                if truthy(g(&backup, k)) { n = g(&backup, k).clone(); break; }
            }
            if truthy(&n) { fmtv(&n) } else { "?".into() }
        } else { "?".into() };
        call.push(format!("watch_backup:{}:{}:{}:token_present={}:chat={}",
            fmtv(&bid), name, bname, if truthy(g(inp, "token_present")) { "True" } else { "False" }, fmtv(chat)));
    }
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    body.insert("backup".into(), backup);
    body.insert("profile".into(), prof);
    if !paid {
        let new_count = match count.as_i64() {
            Some(c) => json!(c + 1),
            None => match count.as_f64() {
                Some(c) => json!(c + 1.0), None => count.clone(),
            },
        };
        body.insert("count".into(), new_count);
        body.insert("limit".into(), limit);
    }
    route(200, Value::Object(body), Some(calls(call)), None)
}

fn restore_boot_route(inp: &Value) -> Value {
    let body_in = obj(g(inp, "body"));
    let iid = g(inp, "id").clone();
    if !truthy(body_in.get("confirm").unwrap_or(&Value::Null)) {
        return err(400, "请确认恢复（confirm=true）", Some(calls(vec![])), None, None);
    }
    let raw_bid = {
        let b = body_in.get("backup_id").cloned().unwrap_or(Value::Null);
        if truthy(&b) { b } else { body_in.get("backup").cloned().unwrap_or(json!("")) }
    };
    let backup_id = strip(&raw_bid);
    if !truthy(&backup_id) {
        return err(400, "backup_id 不能为空", Some(calls(vec![])), None, None);
    }
    let mut call = vec!["resolve".to_string()];
    let name = detail_name(inp);
    let d = unwrap(g(inp, "detail"));
    let state = if d.is_object() { state_of(&d) } else { String::new() };
    if state != "RUNNING" && state != "STOPPED" {
        return err(400, &format!("实例当前状态是 {}，只有运行中或已停止的实例才能恢复引导卷",
            if state.is_empty() { "未知".into() } else { state }),
            Some(calls(call)), None, None);
    }
    call.push("attachment".into());
    let att = g(inp, "attachment");
    if att.is_null() {
        return err(400, "找不到该实例当前挂载的启动盘", Some(calls(call)), None, None);
    }
    let volume = volume_of(att);
    let backup = obj(g(inp, "backup"));
    let bvol = ["volume_id", "boot_volume_id", "volumeId"].iter()
        .find_map(|k| backup.get(*k).filter(|v| truthy(v)).cloned());
    if let Some(bv) = &bvol {
        if *bv != volume {
            return err(400, "该备份不属于这台实例的启动盘", Some(calls(call)), None, None);
        }
    }
    let bstate = state_of(&Value::Object(backup.clone()));
    if bstate != "AVAILABLE" {
        return err(400, &format!("备份当前状态是 {}，只有 AVAILABLE 状态的备份才能恢复",
            if bstate.is_empty() { "未知".into() } else { bstate }),
            Some(calls(call)), None, None);
    }
    let size = ["size_in_gbs", "sizeInGBs", "size"].iter()
        .find_map(|k| backup.get(*k).filter(|v| !v.is_null()).cloned())
        .unwrap_or(json!(0));
    let space = g(inp, "space");
    if space.is_object() {
        let okv = space.get("ok").cloned().unwrap_or(json!(true));
        if !truthy(&okv) {
            let remaining = space.get("remaining").filter(|v| !v.is_null())
                .or_else(|| space.get("remaining_gb")).cloned()
                .unwrap_or(json!(0));
            return err(400, &format!("启动盘额度不足：还剩 {}GB，新盘需要 {}GB。请先删除不用的启动盘再恢复。",
                fmtv(&remaining), fmtv(&size)), Some(calls(call)), None, None);
        }
    } else if space == &json!(false) {
        return err(400, &format!("启动盘额度不足：还剩 0GB，新盘需要 {}GB。请先删除不用的启动盘再恢复。",
            fmtv(&size)), Some(calls(call)), None, None);
    }
    call.push(format!("notify:token_present={}:chat={}",
        if truthy(g(inp, "token_present")) { "True" } else { "False" }, fmtv(g(inp, "chat"))));
    let display = ["display_name", "displayName", "name"].iter()
        .find_map(|k| backup.get(*k).filter(|v| truthy(v)).map(|v| fmtv(v)))
        .unwrap_or_else(|| "?".into());
    call.push(format!("start_restore:{}:{}:{}:{}",
        fmtv(g(inp, "compartment")), name, fmtv(&backup_id), display));
    let stage = g(inp, "error_stage").as_str().unwrap_or("");
    let text = g(inp, "error_text").as_str().filter(|s| !s.is_empty());
    if stage == "value" {
        let status = match text {
            Some(t) if t.contains("正在换盘") || t.contains("正在缩容") => 409,
            _ => 400,
        };
        return err(status, text.unwrap_or("参数错误"), Some(calls(call)), None, None);
    }
    if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    let task_id = if truthy(g(inp, "task_id")) { g(inp, "task_id").clone() }
        else { json!("task-1") };
    route(200, json!({"ok": true, "id": iid, "task": task_id,
        "task_id": task_id, "message": "引导卷恢复已开始，进度请在任务页查看"}),
        Some(calls(call)), Some(json!(["list", "volumes", "quota"])))
}

fn watchdog_host(inp: &Value) -> Value {
    let ip = if truthy(g(inp, "ip_error")) { Value::Null }
        else { g(inp, "ip").clone() };
    let mut host = g(inp, "host").clone();
    if host.is_object() {
        host = if truthy(g(&host, "host")) { g(&host, "host").clone() }
            else { g(&host, "ip").clone() };
    }
    let out_host = if truthy(&host) { host }
        else if truthy(&ip) { ip.clone() } else { Value::Null };
    json!({"host": out_host, "ip": ip})
}

fn labels_of(inp: &Value) -> (String, String) {
    let labels = g(inp, "labels");
    if labels.is_object() {
        let zh = ["zh", "label_zh"].iter()
            .find_map(|k| labels.get(*k).filter(|v| truthy(v)).map(|v| fmtv(v)))
            .unwrap_or_else(|| "看门狗".into());
        let en = ["en", "label_en"].iter()
            .find_map(|k| labels.get(*k).filter(|v| truthy(v)).map(|v| fmtv(v)))
            .unwrap_or_else(|| "Watchdog".into());
        (zh, en)
    } else if let Some(s) = labels.as_str() {
        if s.is_empty() { ("看门狗".into(), "Watchdog".into()) }
        else { (s.to_string(), s.to_string()) }
    } else { ("看门狗".into(), "Watchdog".into()) }
}
fn guard_of(inp: &Value) -> Value {
    let gk = g(inp, "guard_key");
    if gk.is_object() {
        let c = gk.get("configured").cloned().unwrap_or(json!(true));
        json!({"configured": truthy(&c)})
    } else { json!({"configured": truthy(gk)}) }
}
fn record_state_date(record: Option<&Value>) -> (Value, String) {
    match record {
        Some(r) if r.is_object() => {
            let state = if truthy(g(r, "state")) { g(r, "state").clone() }
                else { g(r, "status").clone() };
            let date_raw = if truthy(g(r, "updated")) { g(r, "updated").clone() }
                else { g(r, "date").clone() };
            let date = date_raw.as_str().map(|s| {
                s.chars().take(10).collect::<String>()
            }).unwrap_or_default();
            (state, date)
        }
        _ => (Value::Null, String::new()),
    }
}

fn watchdog_status_route(inp: &Value) -> Value {
    let mut call = vec!["resolve".to_string()];
    let stage = g(inp, "error_stage").as_str().unwrap_or("");
    if stage == "value" || stage == "oci" {
        if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    }
    for c in ["safe_ip", "record", "guard_key", "labels", "host"] {
        call.push(c.into());
    }
    let guard = guard_of(inp);
    let (zh, en) = labels_of(inp);
    let record = if g(inp, "record").is_object() {
        Some(g(inp, "record").clone())
    } else { None };
    let (state, date) = record_state_date(record.as_ref());
    let mut host = g(inp, "host").clone();
    if host.is_object() {
        host = if truthy(g(&host, "host")) { g(&host, "host").clone() }
            else { g(&host, "ip").clone() };
    }
    if !truthy(&host) {
        let reason_zh = "未配置 SSH 密钥或无公网 IP";
        let reason_en = "no SSH key configured or no public IP";
        let (label_zh, label_en) = if record.is_some() && truthy(&state) {
            let since_zh = if date.is_empty() { "上次状态".to_string() }
                else { format!("上次状态（{}）", date) };
            let since_en = if date.is_empty() { "last state".to_string() }
                else { format!("last state ({})", date) };
            (format!("{}（未实时探测：{}， {}）", zh, reason_zh, since_zh),
             format!("{} (not probed: {}, {})", en, reason_en, since_en))
        } else if record.is_some() {
            (format!("{}（未实时探测：{}）", zh, reason_zh),
             format!("{} (not probed: {})", en, reason_en))
        } else {
            (format!("看门狗：未检测（{}，无法实时探测）", reason_zh),
             format!("Watchdog: not checked ({}; cannot probe)", reason_en))
        };
        return route(200, json!({"ok": true, "watchdog": Value::Null,
            "can_probe": false, "guard": guard, "state": state,
            "error": Value::Null, "probe_error": reason_zh,
            "label_zh": label_zh, "label_en": label_en, "label": label_zh}),
            Some(calls(call)), None);
    }
    call.push("probe".into());
    let mut exc: Option<String> = None;
    if g(inp, "valid") == &json!(false) {
        exc = Some(format!("探针输出无效（退出码 {}）", fmtv(g(inp, "code"))));
    } else if truthy(g(inp, "probe_error")) {
        let pe = g(inp, "probe_error");
        let text = pe.as_str().map(|s| s.to_string())
            .unwrap_or_else(|| "探测失败".into());
        let kind = g(inp, "probe_error_kind");
        if !kind.is_null() && kind.as_str() != Some("remote") {
            call.push(format!("warning:{}", text));
        }
        exc = Some(text);
    }
    if let Some(exc) = exc {
        call.push("record_failure".into());
        if truthy(g(inp, "record_error")) {
            call.push("warning:record_failure".into());
        }
        let (label_zh, label_en) = if record.is_some() && truthy(&state) {
            let since_zh = if date.is_empty() { "上次状态，".to_string() }
                else { format!("上次状态（{}），", date) };
            let since_en = if date.is_empty() { "last state, ".to_string() }
                else { format!("last state ({}), ", date) };
            (format!("{}（{}本次探测失败：{}）", zh, since_zh, exc),
             format!("{} ({}probe failed: {})", en, since_en, exc))
        } else if record.is_some() {
            (format!("{}（本次探测失败：{}）", zh, exc),
             format!("{} (probe failed: {})", en, exc))
        } else {
            (format!("看门狗：未知（{}）", exc),
             format!("Watchdog: unknown ({})", exc))
        };
        return route(200, json!({"ok": true, "watchdog": Value::Null,
            "can_probe": true, "guard": guard, "state": state,
            "error": exc, "probe_error": exc,
            "label_zh": label_zh, "label_en": label_en, "label": label_zh}),
            Some(calls(call)), None);
    }
    let mut status = g(inp, "status").clone();
    if status.is_null() { status = g(inp, "probe_state").clone(); }
    if let Some(s) = status.as_str() { status = json!({"state": s}); }
    let new_record = if truthy(g(inp, "new_record")) {
        g(inp, "new_record").clone()
    } else if truthy(&status) { status.clone() }
    else { record.clone().unwrap_or(Value::Null) };
    call.push("probe_writeback".into());
    if truthy(g(inp, "write_error")) { call.push("warning:writeback".into()); }
    let skipped = g(inp, "write_result").as_str() == Some("skipped")
        || truthy(g(inp, "skipped"));
    let (label_zh, label_en) = if skipped {
        (format!("{}（实时探测完成，但状态已被更新，未回写）", zh),
         format!("{} (probed, but state changed meanwhile; not written back)", en))
    } else { (zh, en) };
    let (new_state, _) = record_state_date(
        if status.is_object() { Some(&status) } else { None });
    let out_state = if truthy(&new_state) { new_state } else { state };
    route(200, json!({"ok": true, "watchdog": status, "can_probe": true,
        "guard": guard, "state": out_state, "error": Value::Null,
        "probe_error": Value::Null, "skipped": skipped,
        "new_record": new_record, "label_zh": label_zh,
        "label_en": label_en, "label": label_zh}), Some(calls(call)), None)
}

fn refresh_cpu_route(inp: &Value) -> Value {
    let mut call = vec!["resolve".to_string()];
    let stage = g(inp, "error_stage").as_str().unwrap_or("");
    if stage == "value" || stage == "oci" {
        if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    }
    call.push("host".into());
    if !truthy(g(inp, "host")) {
        return route(200, json!({"ok": true, "model": Value::Null,
            "message": "该实例无公网 IP 或未配置 SSH 密钥，无法检测"}),
            Some(calls(call)), None);
    }
    call.push("get_cpu:force".into());
    let model = g(inp, "model");
    if !truthy(model) {
        let err_text = if truthy(g(inp, "cpu_error")) {
            g(inp, "cpu_error").clone()
        } else if truthy(g(inp, "error_text")) {
            g(inp, "error_text").clone()
        } else { json!("SSH 连不上该实例") };
        return route(200, json!({"ok": true, "model": Value::Null,
            "error": err_text,
            "message": format!("CPU 型号检测失败：{}", fmtv(&err_text))}),
            Some(calls(call)), None);
    }
    route(200, json!({"ok": true, "model": model,
        "message": format!("CPU 型号：{}", fmtv(model))}),
        Some(calls(call)), Some(json!(["list"])))
}

fn watchdog_toggle_route(inp: &Value) -> Value {
    let body_in = obj(g(inp, "body"));
    let enabled = match body_in.get("enabled") {
        Some(v) if !v.is_null() => v.clone(), _ => json!(true),
    };
    let mut call = vec!["resolve".to_string()];
    if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    call.push("host".into());
    if !truthy(g(inp, "host")) {
        return err(400, "该实例无公网 IP 或未配置 SSH 密钥",
                   Some(calls(call)), None, None);
    }
    if truthy(&enabled) {
        for c in ["install_watchdog", "bark", "run", "put", "vnstat"] {
            call.push(c.into());
        }
    } else { call.push("disable_watchdog".into()); }
    let result = obj(g(inp, "result"));
    let action = {
        let a = result.get("action").cloned().unwrap_or(Value::Null);
        if truthy(&a) { a } else if truthy(g(inp, "action")) {
            g(inp, "action").clone()
        } else if truthy(&enabled) { json!("installed") }
        else { json!("disabled") }
    };
    let ip = if truthy(g(inp, "ip_error")) { Value::Null }
        else if truthy(g(inp, "public_ip")) { g(inp, "public_ip").clone() }
        else { g(inp, "ip").clone() };
    call.push(format!("record:{}:{}:{}",
        if truthy(&enabled) { "enabled" } else { "disabled" },
        fmtv(&ip), fmtv(&action)));
    let mut message = match action.as_str().unwrap_or("") {
        "installed" => "看门狗已安装并开启",
        "upgraded" => "看门狗已升级到自动识别端口版并开启",
        "enabled" => "看门狗已重新开启",
        "already" => "看门狗已经是开启状态",
        "repaired" => "看门狗已修复并开启（定时任务/脚本已恢复）",
        "disabled" => "看门狗已关闭（cron 已摘，熔断/限速已解除）",
        "already_off" => "看门狗已经是关闭状态",
        _ => "操作完成",
    }.to_string();
    if matches!(action.as_str(), Some("installed") | Some("upgraded") | Some("enabled"))
        && result.get("test") == Some(&json!(false)) {
        message += "（测试推送没发出去，请检查 Bark 配置）";
    }
    route(200, json!({"ok": true, "id": g(inp, "id"), "action": action,
        "message": message}), Some(calls(call)), None)
}

fn get_ssh_port_route(inp: &Value) -> Value {
    route(200, json!({"ok": true, "port": g(inp, "port")}),
          Some(calls(vec!["recorded_port".into()])), None)
}

fn set_ssh_port_route(inp: &Value) -> Value {
    let body_in = obj(g(inp, "body"));
    let port_raw = body_in.get("ssh_port").cloned()
        .or_else(|| body_in.get("port").cloned())
        .unwrap_or_else(|| g(inp, "port").clone());
    let port: Option<i64> = match &port_raw {
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 { Some(f as i64) } else { None }
            } else { None }
        }
        _ => None,
    };
    let port = match port {
        Some(p) if (1..=65535).contains(&p) => p,
        _ => return err(400, "SSH 端口必须是 1–65535 的整数",
                        Some(calls(vec![])), None, None),
    };
    let mut call = vec![format!("update_port:{}", port)];
    if g(inp, "updated") == &json!(false) {
        return err(500, "保存 SSH 端口失败", Some(calls(call)), None, None);
    }
    call.push("pin".into());
    route(200, json!({"ok": true, "port": port,
        "message": format!("SSH 端口已记录：{}", port)}),
        Some(calls(call)), None)
}

fn fix_network_route(inp: &Value) -> Value {
    let mut call = vec!["resolve".to_string()];
    let stage = g(inp, "error_stage").as_str().unwrap_or("");
    if stage == "value" || stage == "oci" {
        if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    }
    call.push("host".into());
    if !truthy(g(inp, "host")) {
        return err(400, "该实例无公网 IP 或未配置 SSH 密钥",
                   Some(calls(call)), None, None);
    }
    call.push("run_fix:timeout=120".into());
    if stage == "remote" {
        if let Some(e) = stage_err(inp, Some(calls(call.clone())), None) { return e; }
    }
    let code = g(inp, "code");
    let code_ok = code.is_null() || code == &json!(0);
    if !code_ok {
        let raw = if truthy(g(inp, "err")) { g(inp, "err").clone() }
            else if truthy(g(inp, "out")) { g(inp, "out").clone() }
            else { json!("") };
        let text = raw.as_str().map(|s| {
            let t = s.trim();
            let chars: Vec<char> = t.chars().collect();
            let start = chars.len().saturating_sub(200);
            chars[start..].iter().collect::<String>()
        }).unwrap_or_default();
        return err(502, &format!("修复网络配置失败：{}", text),
                   Some(calls(call)), None, None);
    }
    route(200, json!({"ok": true,
        "message": "网络配置已修复（inet6 auto，原配置已备份），dhcpcd 将常驻续租"}),
        Some(calls(call)), None)
}

fn instances3_body_defaults(_inp: &Value) -> Value {
    json!({"watchdog": {"enabled": true},
           "ssh_port": {"ssh_port": {"required": true}}})
}

fn instances3_constants(_inp: &Value) -> Value {
    json!({"version": "3.42", "backup_free_limit": 5, "fix_timeout": 120,
        "reauth": [],
        "routes": [
            {"method": "GET", "path": "/api/instances/{id}/boot-backups"},
            {"method": "POST", "path": "/api/instances/{id}/boot-backups"},
            {"method": "POST", "path": "/api/instances/{id}/boot-backups/restore"},
            {"method": "GET", "path": "/api/instances/{id}/watchdog"},
            {"method": "POST", "path": "/api/instances/{id}/watchdog"},
            {"method": "POST", "path": "/api/instances/{id}/cpu/refresh"},
            {"method": "GET", "path": "/api/instances/{id}/ssh-port"},
            {"method": "PUT", "path": "/api/instances/{id}/ssh-port"},
            {"method": "POST", "path": "/api/instances/{id}/fix-network"}
        ]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "boot_backups_route" => boot_backups_route(inp),
        "create_boot_backup_route" => create_boot_backup_route(inp),
        "restore_boot_route" => restore_boot_route(inp),
        "watchdog_host" => watchdog_host(inp),
        "watchdog_status_route" => watchdog_status_route(inp),
        "refresh_cpu_route" => refresh_cpu_route(inp),
        "watchdog_toggle_route" => watchdog_toggle_route(inp),
        "get_ssh_port_route" => get_ssh_port_route(inp),
        "set_ssh_port_route" => set_ssh_port_route(inp),
        "fix_network_route" => fix_network_route(inp),
        "instances3_body_defaults" => instances3_body_defaults(inp),
        "instances3_constants" => instances3_constants(inp),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = io::stdin().read_to_string(&mut buf);
    if buf.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&buf);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json", "message": "invalid json"}})),
        Ok(v) => {
            if g(&v, "schema_version") != &json!(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version", "message": "schema_version must be 1"}}))
            } else if !g(&v, "op").is_string() {
                (1, json!({"ok": false, "error": {"code": "bad_input", "message": "op required"}}))
            } else {
                let op = g(&v, "op").as_str().unwrap().to_string();
                let inp = if g(&v, "input").is_object() { g(&v, "input").clone() } else { json!({}) };
                match dispatch(&op, &inp) {
                    Some(result) => (0, json!({"ok": true, "result": result})),
                    None => (1, json!({"ok": false, "error": {"code": "unknown_op", "message": "unknown op"}})),
                }
            }
        }
    };
    println!("{}", out.to_string());
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restore_confirm() {
        let r = restore_boot_route(&json!({"id": "i1", "body": {}}));
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn watchdog_no_host() {
        let r = watchdog_status_route(&json!({"id": "i1"}));
        assert_eq!(r["body"]["can_probe"], json!(false));
    }
    #[test]
    fn ssh_port_range() {
        let r = set_ssh_port_route(&json!({"body": {"ssh_port": 0}}));
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn constants() {
        assert_eq!(instances3_constants(&json!({}))["fix_timeout"], json!(120));
    }
}
