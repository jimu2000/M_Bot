//! batch57 pure-logic core: web/routes/system+monthly_cost (VERSION 3.42).
//! stdin JSON {schema_version:1, op, input} -> stdout JSON envelope.
//! No network/file/env/time. Synthetic samples/profile/costs only.
use serde_json::{json, Map, Value};
use std::io::Read;

fn get<'a>(i: &'a Value, k: &str) -> &'a Value {
    i.get(k).unwrap_or(&Value::Null)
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
fn py_str(v: &Value) -> String {
    match v {
        Value::String(x) => x.clone(),
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{}.0", f as i64)
                } else {
                    format!("{}", f)
                }
            }
        }
        _ => v.to_string(),
    }
}
fn num(v: &Value, default: f64) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(default),
        _ => default,
    }
}
fn int_or(v: &Value, default: i64) -> i64 {
    match v {
        Value::Null => default,
        Value::Bool(b) => if *b { 1 } else { 0 },
        Value::Number(n) => n.as_f64().map(|x| x as i64).unwrap_or(default),
        Value::String(s) => s.trim().parse::<i64>().unwrap_or(default),
        _ => default,
    }
}
fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn lines(v: &Value) -> Vec<String> {
    arr(v).iter().map(|x| match x {
        Value::String(s) => s.clone(),
        _ => py_str(x),
    }).collect()
}
/// Python round(x, digits): banker's rounding on exact binary value.
/// Rust float formatting rounds half-to-even on exact value, matching.
fn py_round(x: f64, digits: usize) -> f64 {
    if !x.is_finite() {
        return x;
    }
    format!("{:.*}", digits, x).parse::<f64>().unwrap_or(x)
}
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn route_error(kind: &Value, text: &Value) -> Option<Value> {
    if !truthy(kind) {
        return None;
    }
    if kind.as_str() == Some("ValueError") {
        Some(err(400, text.clone()))
    } else {
        let t = if text.is_null() { String::new() } else { py_str(text) };
        Some(err(502, json!(format!("<oci_error:{}>", t))))
    }
}
fn ok_merge(report: &Value) -> Value {
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    if let Some(o) = report.as_object() {
        for (k, v) in o {
            body.insert(k.clone(), v.clone());
        }
    }
    json!({"status": 200, "body": Value::Object(body)})
}

fn cpu_times(i: &Value) -> Value {
    let line = match get(i, "line") {
        Value::String(s) => s.clone(),
        Value::Null => String::new(),
        v => py_str(v),
    };
    let parts: Vec<&str> = line.split_whitespace().collect();
    let values: Vec<i64> = parts.iter().skip(1)
        .map(|p| p.parse::<i64>().unwrap_or(0)).collect();
    let total: i64 = values.iter().sum();
    let mut idle = 0i64;
    if values.len() > 3 { idle += values[3]; }
    if values.len() > 4 { idle += values[4]; }
    json!([total, idle])
}

fn net_bytes(i: &Value) -> Value {
    let (mut rx, mut tx) = (0i64, 0i64);
    for line in lines(get(i, "lines")) {
        let pos = match line.find(':') {
            Some(p) => p,
            None => continue,
        };
        let (name, rest) = line.split_at(pos);
        if name.trim() == "lo" {
            continue;
        }
        let fields: Vec<&str> = rest[1..].split_whitespace().collect();
        if let Some(f) = fields.first() {
            rx += f.parse::<i64>().unwrap_or(0);
        }
        if let Some(f) = fields.get(8) {
            tx += f.parse::<i64>().unwrap_or(0);
        }
    }
    json!([rx, tx])
}

fn meminfo(i: &Value) -> Value {
    let mut out = Map::new();
    for line in lines(get(i, "lines")) {
        let pos = match line.find(':') {
            Some(p) => p,
            None => continue,
        };
        let (key, rest) = line.split_at(pos);
        let parts: Vec<&str> = rest[1..].split_whitespace().collect();
        if parts.is_empty() {
            continue;
        }
        let val = parts[0].parse::<i64>().unwrap_or(0);
        out.insert(key.trim().to_string(), json!(val));
    }
    Value::Object(out)
}

fn cpu_model(i: &Value) -> Value {
    if truthy(get(i, "read_error")) {
        return json!("unknown");
    }
    for line in lines(get(i, "lines")) {
        if line.starts_with("model name") {
            let value = line.splitn(2, ':').nth(1).unwrap_or("").trim();
            return json!(if value.is_empty() { "unknown" } else { value });
        }
    }
    json!("unknown")
}

fn process_rss(i: &Value) -> Value {
    if truthy(get(i, "error")) {
        return json!(0.0);
    }
    for line in lines(get(i, "lines")) {
        if line.starts_with("VmRSS:") {
            let parts: Vec<&str> = line.split_whitespace().collect();
            return match parts.get(1).and_then(|p| p.parse::<i64>().ok()) {
                Some(kb) => json!(py_round(kb as f64 / 1024.0, 1)),
                None => json!(0.0),
            };
        }
    }
    json!(0.0)
}

fn uptime_seconds(i: &Value) -> Value {
    if truthy(get(i, "error")) {
        return json!(0);
    }
    let text = match get(i, "text") {
        Value::String(s) => s.clone(),
        Value::Null => return json!(0),
        v => py_str(v),
    };
    match text.split_whitespace().next()
        .and_then(|p| p.parse::<f64>().ok()) {
        Some(f) => json!(f as i64),
        None => json!(0),
    }
}

fn pair(samples: &Value, k: &str) -> (f64, f64) {
    let a = arr(get(samples, k));
    (a.first().map(|v| num(v, 0.0)).unwrap_or(0.0),
     a.get(1).map(|v| num(v, 0.0)).unwrap_or(0.0))
}
fn cpu_percent(samples: &Value) -> f64 {
    let (t1, i1) = pair(samples, "cpu1");
    let (t2, i2) = pair(samples, "cpu2");
    let dt = t2 - t1;
    if dt <= 0.0 {
        return 0.0;
    }
    py_round(100.0 * (1.0 - (i2 - i1) / dt), 1)
}
fn net_rate(samples: &Value, interval: &Value) -> (i64, i64) {
    let (rx1, tx1) = pair(samples, "net1");
    let (rx2, tx2) = pair(samples, "net2");
    let mut iv = if interval.is_null() { 0.1 } else { num(interval, 0.1) };
    if iv == 0.0 {
        iv = 0.1;
    }
    (((rx2 - rx1) / iv) as i64, ((tx2 - tx1) / iv) as i64)
}
fn mem_parts(mem: &Value) -> (f64, f64, f64, f64) {
    let total = num(get(mem, "MemTotal"), 0.0);
    let avail = num(get(mem, "MemAvailable"), 0.0);
    let used = total - avail;
    let percent = if total != 0.0 { py_round(100.0 * used / total, 1) } else { 0.0 };
    (total, avail, used, percent)
}
fn disk_parts(disk: &Value) -> (f64, f64, f64, f64) {
    let total = num(get(disk, "total"), 0.0);
    let used = num(get(disk, "used"), 0.0);
    let free = num(get(disk, "free"), 0.0);
    let percent = if total != 0.0 { py_round(100.0 * used / total, 1) } else { 0.0 };
    (total, used, free, percent)
}

fn health_status(i: &Value) -> Value {
    let samples = get(i, "samples");
    let (total, avail, used, mpercent) = mem_parts(get(i, "mem"));
    let (dtotal, dused, dfree, dpercent) = disk_parts(get(i, "disk"));
    let (rx, tx) = net_rate(samples, get(i, "interval"));
    let cores = get(i, "cores");
    json!({
        "cpu": {"model": get(i, "model"),
                "cores": if truthy(cores) { cores.clone() } else { json!(0) },
                "usagePercent": cpu_percent(samples)},
        "memory": {"totalGB": py_round(total / 1048576.0, 1),
                   "usedGB": py_round(used / 1048576.0, 1),
                   "availableGB": py_round(avail / 1048576.0, 1),
                   "percent": mpercent},
        "disk": {"totalGB": py_round(dtotal / 1073741824.0, 1),
                 "usedGB": py_round(dused / 1073741824.0, 1),
                 "freeGB": py_round(dfree / 1073741824.0, 1),
                 "percent": dpercent},
        "network": {"rxBytesPerSec": rx, "txBytesPerSec": tx},
        "processRssInMB": if get(i, "rss").is_null() { json!(0.0) } else { get(i, "rss").clone() },
        "uptimeSeconds": if get(i, "uptime").is_null() { json!(0) } else { get(i, "uptime").clone() },
        "sampledAt": int_or(get(i, "now"), 0),
    })
}

fn system_status(i: &Value) -> Value {
    let samples = get(i, "samples");
    let (total, avail, used, mpercent) = mem_parts(get(i, "mem"));
    let (dtotal, dused, dfree, dpercent) = disk_parts(get(i, "disk"));
    let (rx, tx) = net_rate(samples, get(i, "interval"));
    json!({
        "cpu_percent": cpu_percent(samples),
        "memory": {"total_mb": py_round(total / 1024.0, 1),
                   "used_mb": py_round(used / 1024.0, 1),
                   "available_mb": py_round(avail / 1024.0, 1),
                   "percent": mpercent},
        "disk": {"total_gb": py_round(dtotal / 1073741824.0, 1),
                 "used_gb": py_round(dused / 1073741824.0, 1),
                 "free_gb": py_round(dfree / 1073741824.0, 1),
                 "percent": dpercent},
        "network": {"rx_bytes_per_sec": rx, "tx_bytes_per_sec": tx},
    })
}

fn detect_services(i: &Value) -> Value {
    let unit = match get(i, "unit_dir") {
        Value::String(s) if !s.is_empty() => s.clone(),
        _ => "/etc/systemd/system".to_string(),
    };
    let existing: Vec<String> = arr(get(i, "existing_files")).iter()
        .filter_map(|v| v.as_str().map(|s| s.to_string())).collect();
    let has = |name: &str| existing.iter().any(|f| f == &format!("{}.service", name));
    let web = ["mbot-web", "rbot-clone-web"].iter()
        .find(|n| has(n)).map(|n| n.to_string());
    match web {
        None => json!({"unit_dir": unit, "web": null, "bot": null}),
        Some(web) => {
            let prefix = web.rsplit_once('-').map(|(p, _)| p).unwrap_or("");
            let bot_name = format!("{}-bot", prefix);
            let bot = if has(&bot_name) { json!(bot_name) } else { Value::Null };
            json!({"unit_dir": unit, "web": web, "bot": bot})
        }
    }
}

fn restart_decision(i: &Value) -> Value {
    let web = get(i, "web");
    if !truthy(web) {
        return err(500, json!("找不到面板服务（非 systemd 安装），请手动重启"));
    }
    let bot = get(i, "bot");
    let mut services = vec![web.clone()];
    if truthy(bot) {
        services.push(bot.clone());
    }
    let message = if truthy(bot) {
        "正在重启面板与机器人，稍后页面自动刷新"
    } else {
        "正在重启面板，稍后页面自动刷新"
    };
    let mut command = vec![json!("systemctl"), json!("restart")];
    command.extend(services.iter().cloned());
    json!({"status": 200,
           "body": {"ok": true, "message": message, "with_bot": truthy(bot)},
           "services": services, "delay_seconds": 1, "daemon": true,
           "command": command, "check": false,
           "stdout": "DEVNULL", "stderr": "DEVNULL"})
}

fn valid_month(m: &str) -> bool {
    let b = m.as_bytes();
    if b.len() != 7 || b[4] != b'-' {
        return false;
    }
    if !b[..4].iter().all(|c| c.is_ascii_digit()) {
        return false;
    }
    match m[5..].parse::<i64>() {
        Ok(mm) => (1..=12).contains(&mm),
        Err(_) => false,
    }
}

fn monthly_route(i: &Value) -> Value {
    let month_v = if get(i, "month").is_null() {
        get(i, "now_month").clone()
    } else {
        get(i, "month").clone()
    };
    let month = match &month_v {
        Value::String(s) if valid_month(s) => s.clone(),
        _ => return err(400, json!(format!(
            "month 格式不对：{}，应为 YYYY-MM", py_str(&month_v)))),
    };
    let key = format!("month:{}", month);
    let mono = num(get(i, "monotonic"), 0.0);
    let entry = get(i, "entry");
    if !truthy(get(i, "refresh")) && truthy(entry)
        && mono < num(get(entry, "expires"), 0.0) {
        return json!({"status": 200, "body": get(entry, "payload"),
                      "cached": true, "cache_key": key});
    }
    if let Some(e) = route_error(get(i, "error_kind"), get(i, "error_text")) {
        return e;
    }
    let accounts = arr(get(i, "accounts"));
    let mut totals = Map::new();
    for acc in &accounts {
        if !acc.is_object() || truthy(get(acc, "error")) {
            continue;
        }
        let currency = match get(acc, "currency") {
            Value::String(s) if !s.is_empty() => s.clone(),
            _ => "SGD".to_string(),
        };
        let raw = get(acc, "mtd_cost");
        let cost = if !truthy(raw) {
            0.0
        } else {
            match raw {
                Value::Number(n) => n.as_f64().unwrap_or(0.0),
                Value::String(s) => s.trim().parse::<f64>().unwrap_or(0.0),
                Value::Bool(b) => if *b { 1.0 } else { 0.0 },
                _ => 0.0,
            }
        };
        let cur = totals.get(&currency)
            .and_then(|v| v.as_f64()).unwrap_or(0.0);
        totals.insert(currency, json!(cur + cost));
    }
    let totals: Map<String, Value> = totals.into_iter()
        .map(|(k, v)| (k, json!(py_round(v.as_f64().unwrap_or(0.0), 4))))
        .collect();
    let payload = json!({"ok": true, "month": month,
                         "budget": get(i, "budget"),
                         "accounts": accounts,
                         "totals": Value::Object(totals)});
    json!({"status": 200, "body": payload, "cached": false,
           "cache_key": key, "cache_expires": mono + 30.0})
}

fn account_labels(i: &Value) -> Value {
    let labels = get(i, "labels");
    let counts = get(i, "counts");
    let mut billing = Vec::new();
    let mut monthly = Vec::new();
    for name in arr(get(i, "profiles")) {
        let label = match name.as_str().and_then(|n| labels.get(n)) {
            Some(v) => v.clone(),
            None => name.clone(),
        };
        billing.push(json!({"name": name, "label": label}));
        let cnt = name.as_str().and_then(|n| counts.get(n))
            .cloned().unwrap_or(Value::Null);
        monthly.push(json!({"name": name, "label": label, "counts": cnt}));
    }
    json!({"billing": billing, "monthly": monthly})
}

fn billing_check_route(i: &Value) -> Value {
    let o = get(i, "outcome");
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    body.insert("manual".into(), json!(true));
    body.insert("stop_paid".into(), json!(false));
    let alerts = get(o, "alerts");
    body.insert("alerts".into(),
                if truthy(alerts) { alerts.clone() } else { json!([]) });
    if let Some(report) = get(o, "report").as_object() {
        for (k, v) in report {
            body.insert(k.clone(), v.clone());
        }
    }
    json!({"status": 200, "body": Value::Object(body),
           "manual": true, "stop_paid": false})
}

fn daily_update_route(i: &Value) -> Value {
    let on = truthy(get(i, "on"));
    let mut fields = Map::new();
    fields.insert("on".into(), json!(on));
    if on && !truthy(get(i, "current_chat_id")) {
        let mut chat = get(i, "bark_chat_id").clone();
        if !truthy(&chat) {
            let allowed = arr(get(i, "allowed_ids"));
            if let Some(first) = allowed.first() {
                chat = first.clone();
            }
        }
        if truthy(&chat) {
            fields.insert("chat_id".into(), chat);
        }
    }
    let mut out = ok_merge(get(i, "state_report"));
    if let Some(o) = out.as_object_mut() {
        o.insert("fields".into(), Value::Object(fields));
    }
    out
}

fn daily_preview_route(i: &Value) -> Value {
    let profiles = arr(get(i, "profiles"));
    let default_profile = get(i, "default_profile").clone();
    let profile = if profiles.contains(&default_profile) {
        default_profile
    } else if let Some(first) = profiles.first() {
        first.clone()
    } else {
        default_profile
    };
    let kind = get(i, "error_kind");
    if kind.as_str() == Some("OCIError") {
        let text = get(i, "error_text");
        let t = if text.is_null() { String::new() } else { py_str(text) };
        let mut out = err(502, json!(format!("<oci_error:{}>", t)));
        if let Some(o) = out.as_object_mut() {
            o.insert("record".into(), json!({"error": true, "profile": profile}));
        }
        return out;
    }
    if truthy(kind) {
        let mut out = err(502, json!(format!(
            "每日报告预览生成失败：{}", py_str(get(i, "error_text")))));
        if let Some(o) = out.as_object_mut() {
            o.insert("record".into(), json!({"error": true, "profile": profile}));
        }
        return out;
    }
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    if let Some(state) = get(i, "state_report").as_object() {
        for (k, v) in state {
            body.insert(k.clone(), v.clone());
        }
    }
    body.insert("profile".into(), profile.clone());
    body.insert("text".into(), get(i, "text").clone());
    body.insert("summary".into(), json!("<summary>"));
    body.insert("items".into(), json!("<items>"));
    json!({"status": 200, "body": Value::Object(body),
           "record": {"preview": true, "profile": profile}})
}

fn cost_guard_update_route(i: &Value) -> Value {
    let mut fields = Map::new();
    if let Some(body) = get(i, "body").as_object() {
        for (k, v) in body {
            if !v.is_null() {
                fields.insert(k.clone(), v.clone());
            }
        }
    }
    if truthy(get(i, "error")) {
        return err(400, get(i, "error").clone());
    }
    let mut out = ok_merge(get(i, "cfg_report"));
    if let Some(o) = out.as_object_mut() {
        o.insert("fields".into(), Value::Object(fields));
    }
    out
}

fn cost_guard_check_route(i: &Value) -> Value {
    let r = get(i, "result");
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    for k in ["checked", "skipped", "triggered", "errors"] {
        body.insert(k.into(), get(r, k).clone());
    }
    if let Some(report) = get(i, "report").as_object() {
        for (k, v) in report {
            body.insert(k.clone(), v.clone());
        }
    }
    json!({"status": 200, "body": Value::Object(body), "force": true})
}

fn body_defaults() -> Value {
    let mut cg = Map::new();
    for k in ["enabled", "threshold", "check_interval_minutes", "include_free",
              "mode", "protect_last_downscale", "release_unbound_ips",
              "delete_orphan_volumes", "notify"] {
        cg.insert(k.into(), Value::Null);
    }
    let mut ack = Map::new();
    for k in ["delete_instances", "delete_volumes", "release_ips",
              "downscale_protected", "cross_region_delete", "stop_paid"] {
        ack.insert(k.into(), json!(false));
    }
    cg.insert("acknowledged".into(), Value::Object(ack));
    json!({"daily_report": {"on": null},
           "required": {"daily_report": ["on"]},
           "cost_guard": Value::Object(cg)})
}

fn constants() -> Value {
    json!({
        "sample_interval": 0.1,
        "unit_dir": "/etc/systemd/system",
        "web_services": ["mbot-web", "rbot-clone-web"],
        "bot_services": ["mbot-bot", "rbot-clone-bot"],
        "restart_delay_seconds": 1,
        "monthly_cache_seconds": 30,
        "budget": "<budget>",
        "routes": [
            {"method": "GET", "path": "/api/system"},
            {"method": "GET", "path": "/api/system/health"},
            {"method": "POST", "path": "/api/system/restart"},
            {"method": "GET", "path": "/api/monthly-cost"},
            {"method": "GET", "path": "/api/monthly-cost/billing-report"},
            {"method": "POST", "path": "/api/monthly-cost/billing-report/check"},
            {"method": "GET", "path": "/api/monthly-cost/daily-report"},
            {"method": "POST", "path": "/api/monthly-cost/daily-report"},
            {"method": "POST", "path": "/api/monthly-cost/daily-report/preview"},
            {"method": "GET", "path": "/api/monthly-cost/cost-guard"},
            {"method": "POST", "path": "/api/monthly-cost/cost-guard"},
            {"method": "POST", "path": "/api/monthly-cost/cost-guard/check"},
        ],
    })
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "cpu_times" => cpu_times(i),
        "net_bytes" => net_bytes(i),
        "meminfo" => meminfo(i),
        "cpu_model" => cpu_model(i),
        "process_rss" => process_rss(i),
        "uptime_seconds" => uptime_seconds(i),
        "health_status" => health_status(i),
        "system_status" => system_status(i),
        "detect_services" => detect_services(i),
        "restart_decision" => restart_decision(i),
        "monthly_route" => monthly_route(i),
        "account_labels" => account_labels(i),
        "billing_report_route" => ok_merge(get(i, "report")),
        "billing_check_route" => billing_check_route(i),
        "daily_status_route" => ok_merge(get(i, "report")),
        "daily_update_route" => daily_update_route(i),
        "daily_preview_route" => daily_preview_route(i),
        "cost_guard_status_route" => ok_merge(get(i, "report")),
        "cost_guard_update_route" => cost_guard_update_route(i),
        "cost_guard_check_route" => cost_guard_check_route(i),
        "system_monthly_body_defaults" => body_defaults(),
        "system_monthly_constants" => constants(),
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
            if v.get("schema_version").and_then(|s| s.as_i64()) != Some(1) {
                (false, json!({"code": "bad_schema_version"}), 1)
            } else {
                let op = v.get("op").and_then(|s| s.as_str()).unwrap_or("");
                let inp = v.get("input").cloned().unwrap_or(json!({}));
                if !inp.is_object() {
                    (false, json!({"code": "bad_input"}), 1)
                } else {
                    match dispatch(op, &inp) {
                        Some(r) => (true, r, 0),
                        None => (false, json!({"code": "unknown_op"}), 1),
                    }
                }
            }
        }
    };
    if ok {
        println!("{}", json!({"ok": true, "result": body}));
    } else {
        println!("{}", json!({"ok": false, "error": body}));
    }
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cpu_idle_columns() {
        let r = dispatch("cpu_times", &json!({"line": "cpu 100 0 50 800 50"})).unwrap();
        assert_eq!(r, json!([1000, 850]));
        let r = dispatch("cpu_times", &json!({"line": "cpu 1 2 3 4"})).unwrap();
        assert_eq!(r, json!([10, 4]));
    }
    #[test]
    fn banker_round() {
        assert_eq!(py_round(2.5, 0), 2.0);
        assert_eq!(py_round(3.5, 0), 4.0);
        assert_eq!(py_round(0.125, 2), 0.12);
    }
    #[test]
    fn monthly_totals_skip_error() {
        let r = dispatch("monthly_route", &json!({"month": "2026-12",
            "monotonic": 0,
            "accounts": [{"currency": "SGD", "mtd_cost": 1.5},
                         {"error": "x", "mtd_cost": 99},
                         {"mtd_cost": "2.25"}]})).unwrap();
        assert_eq!(r["body"]["totals"]["SGD"], json!(3.75));
        let bad = dispatch("monthly_route", &json!({"month": "2026-13"})).unwrap();
        assert_eq!(bad["status"], json!(400));
    }
    #[test]
    fn detect_prefix_bot_only() {
        let r = dispatch("detect_services", &json!({
            "existing_files": ["rbot-clone-web.service", "mbot-bot.service"]})).unwrap();
        assert_eq!(r["web"], json!("rbot-clone-web"));
        assert_eq!(r["bot"], Value::Null);
    }
}
