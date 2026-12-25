// Batch87 pure logic core: tgbot/handlers_extra middle1 (VERSION 3.52, zh).
// stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> { v.get(k) }
fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(x)) => x.clone(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e15 { format!("{:.1}", f) }
                else { n.to_string() }
            } else { n.to_string() }
        }
        Some(other) => other.to_string(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Some(Value::String(x)) => !x.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d(v: Option<&Value>) -> Map<String, Value> {
    match v { Some(Value::Object(o)) => o.clone(), _ => Map::new() }
}
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v { Some(Value::Array(a)) => a.clone(), _ => vec![] }
}
fn or_val(opts: &[Option<&Value>], default: Value) -> Value {
    for o in opts { if truthy(*o) { return (*o).unwrap().clone(); } }
    default
}
fn num(v: Option<&Value>, default: f64) -> f64 {
    match v {
        Some(Value::Bool(b)) => if *b { 1.0 } else { 0.0 },
        Some(Value::Number(n)) => n.as_f64().unwrap_or(default),
        Some(Value::String(x)) => x.trim().parse::<f64>().unwrap_or(default),
        _ => default,
    }
}
fn parse_int(v: Option<&Value>, default: Option<i64>) -> Option<i64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1 } else { 0 }),
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else { n.as_f64().map(|f| f as i64) }
        }
        Some(Value::String(x)) => x.trim().parse::<i64>().ok().or(default),
        _ => default,
    }
}
fn stage(inp: &Value) -> Option<String> {
    match get(inp, "error_stage") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => None,
    }
}
fn err_text(inp: &Value, default: &str) -> String {
    s(Some(&or_val(&[get(inp, "error_text"), get(inp, "error")], json!(default))))
}
fn btn(text: &str, data: &str) -> Value { json!({"text": text, "callback_data": data}) }
fn esc(v: Option<&Value>) -> String {
    s(v).replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}
fn fmt2(v: Option<&Value>) -> String { format!("{:.2}", num(v, 0.0)) }
fn profile_names(inp: &Value) -> Vec<String> {
    let mut out = vec![];
    for p in lst(get(inp, "profiles")) {
        if let Value::Object(_) = p {
            let n = or_val(&[get(&p, "name"), get(&p, "profile")], json!(""));
            if truthy(Some(&n)) { out.push(s(Some(&n))); }
        } else if truthy(Some(&p)) {
            out.push(s(Some(&p)));
        }
    }
    out
}
fn label_of(inp: &Value, profile: &str) -> String {
    let labels = d(get(inp, "labels"));
    s(Some(&or_val(&[labels.get(profile)], json!(profile))))
}
fn count_of(inp: &Value, profile: &str) -> i64 {
    match get(inp, "counts") {
        Some(Value::Object(o)) => parse_int(o.get(profile), Some(0)).unwrap_or(0),
        _ => 0,
    }
}
fn quota_keyboard(inp: &Value) -> Value {
    let mut rows = vec![];
    for p in profile_names(inp) {
        rows.push(json!([btn(&format!("{}（{} 区）", label_of(inp, &p),
            count_of(inp, &p)), &format!("q:acct:{}", p))]));
    }
    rows.push(json!([btn("返回", "o:menu")]));
    Value::Array(rows)
}
fn handle_quota(inp: &Value) -> Value {
    json!({"ok": true, "action": "choose_account", "answer": true,
        "text": "请选择账号查看配额：", "keyboard": quota_keyboard(inp),
        "calls": ["answer", "reply"]})
}
fn show_quota(inp: &Value) -> Value {
    let profile = s(Some(&or_val(&[get(inp, "profile")], json!("DEFAULT"))));
    let cfg = d(get(inp, "cfg"));
    let cfgv = Value::Object(cfg);
    let home = s(Some(&or_val(&[get(&cfgv, "region"), get(inp, "home_region")],
        json!("ap-singapore-1"))));
    let region = s(Some(&or_val(&[get(inp, "region")], json!(home.clone()))));
    let multi = truthy(get(inp, "multi"));
    let mut rows = vec![];
    if multi { rows.push(json!([btn("返回区域列表", &format!("q:acct:{}", profile))])); }
    rows.push(json!([btn("返回账号列表", "q:list")]));
    rows.push(json!([btn("Oracle 菜单", "o:menu")]));
    let keyboard = Value::Array(rows);
    if matches!(stage(inp).as_deref(), Some("value" | "oci" | "other")) {
        return json!({"ok": false, "action": "show", "profile": profile,
            "region": region, "multi": multi,
            "text": format!("❌ {}", err_text(inp, "查询配额失败")),
            "keyboard": keyboard, "calls": ["summary"]});
    }
    let summary = get(inp, "summary");
    let label = label_of(inp, &profile);
    let head = if region == home { label } else { format!("{} · {}", label, region) };
    let body = match summary {
        Some(Value::String(x)) if !x.is_empty() => x.clone(),
        Some(Value::Object(o)) if !o.is_empty() => o.iter()
            .map(|(k, v)| format!("{}：{}", k, s(Some(v))))
            .collect::<Vec<_>>().join("\n"),
        _ => "暂无配额数据。".to_string(),
    };
    json!({"ok": true, "action": "show", "profile": profile,
        "region": region, "multi": multi,
        "text": format!("📊 配额（{}）\n\n{}", head, body),
        "keyboard": keyboard, "calls": ["summary"]})
}
fn with_calls(mut out: Value, calls: Value) -> Value {
    if let Value::Object(ref mut o) = out { o.insert("calls".into(), calls); }
    out
}
fn quota_account(inp: &Value) -> Value {
    let profile = s(Some(&or_val(&[get(inp, "profile")], json!(""))));
    let names = profile_names(inp);
    if !names.is_empty() && !names.contains(&profile) {
        return json!({"ok": false, "action": "no_account",
            "text": format!("账号 {} 未配置。", profile),
            "keyboard": quota_keyboard(inp), "calls": ["answer"]});
    }
    let regions = lst(get(inp, "regions"));
    let cfgv = Value::Object(d(get(inp, "cfg")));
    let home = s(Some(&or_val(&[get(&cfgv, "region"), get(inp, "home_region")],
        json!("ap-singapore-1"))));
    let mut inp2 = d(Some(inp));
    inp2.insert("profile".into(), json!(profile));
    if regions.is_empty() {
        inp2.insert("region".into(), json!(home));
        inp2.insert("multi".into(), json!(false));
        return with_calls(show_quota(&Value::Object(inp2)),
            json!(["regions", "summary"]));
    }
    if regions.len() == 1 {
        let r = &regions[0];
        let code = if let Value::Object(_) = r {
            s(Some(&or_val(&[get(r, "code"), get(r, "region"), get(r, "key")],
                json!(home))))
        } else { s(Some(r)) };
        inp2.insert("region".into(), json!(code));
        inp2.insert("multi".into(), json!(false));
        return with_calls(show_quota(&Value::Object(inp2)),
            json!(["regions", "summary"]));
    }
    let mut rows = vec![];
    for r in &regions {
        let (code, name) = if let Value::Object(_) = r {
            let code = s(Some(&or_val(&[get(r, "code"), get(r, "region"),
                get(r, "key")], json!("?"))));
            let name = s(Some(&or_val(&[get(r, "name"), get(r, "label")],
                json!(code.clone()))));
            (code, name)
        } else { (s(Some(r)), s(Some(r))) };
        rows.push(json!([btn(&name, &format!("q:region:{}:{}", profile, code))]));
    }
    rows.push(json!([btn("返回账号列表", "q:list")]));
    json!({"ok": true, "action": "choose_region", "profile": profile,
        "text": format!("请选择 {} 的区域：", label_of(inp, &profile)),
        "keyboard": rows, "calls": ["regions"]})
}
fn quota_region(inp: &Value) -> Value {
    let profile = s(Some(&or_val(&[get(inp, "profile")], json!(""))));
    let names = profile_names(inp);
    if !names.is_empty() && !names.contains(&profile) {
        return json!({"ok": false, "action": "no_account",
            "text": format!("账号 {} 未配置。", profile),
            "keyboard": quota_keyboard(inp), "calls": ["answer"]});
    }
    let mut inp2 = d(Some(inp));
    inp2.insert("multi".into(), json!(true));
    show_quota(&Value::Object(inp2))
}
fn quota_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 { parts[1] } else { "" };
    if action == "list" {
        return with_calls(handle_quota(inp), json!(["answer", "edit"]));
    }
    if action == "acct" && parts.len() == 3 {
        let mut inp2 = d(Some(inp));
        inp2.insert("profile".into(), json!(parts[2]));
        return quota_account(&Value::Object(inp2));
    }
    if action == "region" && parts.len() == 4 {
        let mut inp2 = d(Some(inp));
        inp2.insert("profile".into(), json!(parts[2]));
        inp2.insert("region".into(), json!(parts[3]));
        return quota_region(&Value::Object(inp2));
    }
    json!({"ok": false, "action": "invalid_op", "text": "无效的操作。",
        "keyboard": [[btn("返回", "q:list")]], "calls": ["answer"]})
}

fn fmt_traffic(inp: &Value) -> Value {
    let entries = lst(get(inp, "entries"));
    if entries.is_empty() {
        return json!({"ok": true, "text": "本月暂无流量数据。",
            "counted": 0, "total_rx": 0, "total_tx": 0});
    }
    let guard_label = s(get(inp, "guard_label"));
    let statuses = d(get(inp, "guard_statuses"));
    let mut lines = vec!["📶 本月流量：".to_string()];
    if !guard_label.is_empty() { lines.push(guard_label); }
    let mut counted = 0i64;
    let mut total_rx = 0.0f64;
    let mut total_tx = 0.0f64;
    for (i, e) in entries.iter().enumerate() {
        let e = d(Some(e));
        let ev = Value::Object(e);
        lines.push(String::new());
        let name = s(Some(&or_val(&[get(&ev, "name"), get(&ev, "id")],
            json!(format!("实例{}", i + 1)))));
        let ip = s(Some(&or_val(&[get(&ev, "ip")], json!("无公网 IP"))));
        let city = s(Some(&or_val(&[get(&ev, "city")], json!("unknown"))));
        lines.push(format!("• {}（{} · {}）", name, ip, city));
        let rx = get(&ev, "rx").filter(|v| !v.is_null());
        let tx = get(&ev, "tx").filter(|v| !v.is_null());
        if let (Some(rx), Some(tx)) = (rx, tx) {
            counted += 1;
            total_rx += num(Some(rx), 0.0);
            total_tx += num(Some(tx), 0.0);
            lines.push(format!("  入站 {} GB / 出站 {} GB（合计 {} GB）",
                fmt2(Some(rx)), fmt2(Some(tx)),
                format!("{:.2}", num(Some(rx), 0.0) + num(Some(tx), 0.0))));
        } else {
            lines.push(format!("  暂无数据：{}",
                s(Some(&or_val(&[get(&ev, "error")], json!("unknown"))))));
        }
        let status = or_val(&[get(&ev, "guard_status"),
            statuses.get(&s(get(&ev, "id"))), get(&ev, "auto_status")],
            Value::Null);
        if truthy(Some(&status)) {
            lines.push(format!("  看门狗：{}", s(Some(&status))));
        }
        if truthy(get(&ev, "auto")) {
            lines.push("  自动停机保活：开".into());
        }
        if truthy(get(&ev, "ssh_port")) {
            lines.push(format!("  SSH 端口：{}（已记录）",
                s(get(&ev, "ssh_port"))));
        } else {
            lines.push("  SSH 端口：未记录（使用默认端口探测）".into());
        }
        if truthy(get(&ev, "conflict")) {
            lines.push("  ⚠️ 网络配置冲突，建议修复网络。".into());
        }
        if truthy(get(&ev, "installed")) {
            lines.push("  vnstat 已自动安装。".into());
        }
        if truthy(get(&ev, "fresh")) {
            lines.push("  数据刚刚刷新。".into());
        }
    }
    lines.push(String::new());
    lines.push(format!("合计（{} 台）：入站 {:.2} GB / 出站 {:.2} GB",
        counted, total_rx, total_tx));
    let text = lines.join("\n");
    let text = text.trim_end_matches('\n').to_string();
    let trx = if total_rx == total_rx.trunc() { json!(total_rx as i64) }
        else { json!(total_rx) };
    let ttx = if total_tx == total_tx.trunc() { json!(total_tx as i64) }
        else { json!(total_tx) };
    json!({"ok": true, "text": text, "counted": counted,
        "total_rx": trx, "total_tx": ttx})
}
fn vnstat_missing(inp: &Value) -> Value {
    let text = s(get(inp, "stderr")).to_lowercase();
    json!({"ok": true, "missing": text.contains("vnstat")
        && text.contains("not found")})
}
fn fetch_traffic(inp: &Value) -> Value {
    let instances = lst(get(inp, "instances"));
    let results = d(get(inp, "results"));
    let cities = d(get(inp, "cities"));
    let ports = d(get(inp, "ports"));
    let autos = d(get(inp, "autos"));
    let key_present = truthy(Some(&or_val(
        &[get(inp, "guard_key_present"), get(inp, "key_present")],
        json!(false))));
    let mut entries = vec![];
    let mut logs: Vec<Value> = vec![];
    for inst in &instances {
        let inst = d(Some(inst));
        let iv = Value::Object(inst);
        let state = s(get(&iv, "state"));
        if state != "RUNNING" && !state.is_empty() { continue; }
        let iid = s(Some(&or_val(&[get(&iv, "id")], json!(""))));
        let ip = or_val(&[get(&iv, "ip"), get(&iv, "public_ip")], Value::Null);
        let mut entry = json!({"id": iid,
            "name": s(Some(&or_val(&[get(&iv, "name")], json!(iid.clone())))),
            "ip": if truthy(Some(&ip)) { ip.clone() } else { Value::Null },
            "city": or_val(&[get(&iv, "city"), cities.get(&iid)], Value::Null),
            "auto": truthy(Some(&or_val(&[get(&iv, "auto"), autos.get(&iid)],
                json!(false)))),
            "ssh_port": or_val(&[get(&iv, "ssh_port"), ports.get(&iid)],
                Value::Null),
            "rx": Value::Null, "tx": Value::Null, "error": Value::Null,
            "installed": false,
            "guard_status": get(&iv, "guard_status").cloned().unwrap_or(Value::Null),
            "conflict": truthy(get(&iv, "conflict"))});
        let host = or_val(&[get(&iv, "host"), get(inp, "host"), Some(&ip)],
            Value::Null);
        let set = |entry: &mut Value, k: &str, v: Value| {
            if let Value::Object(ref mut o) = entry { o.insert(k.into(), v); }
        };
        if !truthy(Some(&host)) {
            set(&mut entry, "error", json!(if !key_present {
                "未配置 SSH 密钥" } else { "无公网 IP" }));
            entries.push(entry);
            continue;
        }
        let r = d(results.get(&iid));
        let rv = Value::Object(r);
        if stage(inp).as_deref() == Some("remote")
            || truthy(get(&rv, "ssh_error")) {
            set(&mut entry, "error", json!("SSH 连不上该实例"));
            entries.push(entry);
            continue;
        }
        let code = parse_int(get(&rv, "code"), Some(0)).unwrap_or(0);
        if code != 0 {
            let missing = vnstat_missing(&json!({"stderr": get(&rv, "stderr")}))
                ["missing"].as_bool().unwrap_or(false)
                || truthy(get(&rv, "missing"));
            if missing {
                if truthy(get(&rv, "install_ok")) {
                    set(&mut entry, "installed", json!(true));
                    let retry = d(get(&rv, "retry"));
                    let retryv = Value::Object(retry);
                    if parse_int(get(&retryv, "code"), Some(0)).unwrap_or(0) != 0 {
                        set(&mut entry, "error", json!("vnstat 查询失败"));
                    } else if get(&retryv, "rx").map(|v| v.is_null()).unwrap_or(true)
                        && get(&retryv, "tx").map(|v| v.is_null()).unwrap_or(true) {
                        set(&mut entry, "error", json!("vnstat 无本月数据"));
                    } else {
                        set(&mut entry, "rx",
                            get(&retryv, "rx").cloned().unwrap_or(Value::Null));
                        set(&mut entry, "tx",
                            get(&retryv, "tx").cloned().unwrap_or(Value::Null));
                    }
                } else {
                    logs.push(json!(format!("vnstat 安装失败：{}", iid)));
                    set(&mut entry, "error", json!("vnstat 未安装，自动安装失败"));
                }
            } else {
                set(&mut entry, "error", json!("vnstat 查询失败"));
            }
            entries.push(entry);
            continue;
        }
        if get(&rv, "rx").map(|v| v.is_null()).unwrap_or(true)
            && get(&rv, "tx").map(|v| v.is_null()).unwrap_or(true) {
            set(&mut entry, "error", json!("vnstat 无本月数据"));
        } else {
            set(&mut entry, "rx", get(&rv, "rx").cloned().unwrap_or(Value::Null));
            set(&mut entry, "tx", get(&rv, "tx").cloned().unwrap_or(Value::Null));
        }
        entries.push(entry);
    }
    json!({"ok": true, "entries": entries, "logs": logs,
        "calls": ["list_instances", "fetch"]})
}
fn traffic_keyboard(inp: &Value) -> Value {
    let entries = lst(get(inp, "entries"));
    let key_present = truthy(Some(&or_val(
        &[get(inp, "guard_key_present"), get(inp, "key_present")],
        json!(true))));
    let mut rows = vec![];
    for (i, e) in entries.iter().enumerate() {
        let e = d(Some(e));
        let ev = Value::Object(e);
        if !truthy(get(&ev, "ip")) || !key_present { continue; }
        let name = s(Some(&or_val(&[get(&ev, "name"), get(&ev, "ip")],
            json!(format!("实例{}", i + 1)))));
        let enabled = truthy(Some(&or_val(
            &[get(&ev, "guard_enabled"), get(&ev, "enabled")], json!(false))));
        let action = if enabled { "关闭看门狗" } else { "开启看门狗" };
        rows.push(json!([btn(&format!("{} · {}", action, name),
            &format!("wd:toggle:{}", i))]));
        if truthy(get(&ev, "conflict")) {
            rows.push(json!([btn(&format!("修复网络 · {}", name),
                &format!("wd:fixnet:{}", i))]));
        }
    }
    rows.push(json!([btn("Oracle 菜单", "o:menu")]));
    json!({"ok": true, "keyboard": rows})
}
fn handle_traffic(inp: &Value) -> Value {
    if matches!(stage(inp).as_deref(), Some("value" | "remote" | "other")) {
        return json!({"ok": false,
            "text": format!("❌ {}", err_text(inp, "查询流量失败")),
            "keyboard": [[btn("Oracle 菜单", "o:menu")]], "calls": ["fetch"]});
    }
    let entries = lst(get(inp, "entries"));
    json!({"ok": true, "text": fmt_traffic(inp)["text"], "entries": entries,
        "keyboard": traffic_keyboard(inp)["keyboard"],
        "calls": ["fetch", "store", "reply"]})
}
fn wd_message(act: &str) -> Option<&'static str> {
    match act {
        "installed" => Some("看门狗已安装并开启"),
        "upgraded" => Some("看门狗已升级到自动识别端口版并开启"),
        "enabled" => Some("看门狗已重新开启"),
        "already" => Some("看门狗已经是开启状态"),
        "repaired" => Some("看门狗已修复并开启（定时任务/脚本已恢复）"),
        "disabled" => Some("看门狗已关闭（cron 已摘，熔断/限速已解除）"),
        "already_off" => Some("看门狗已经是关闭状态"),
        _ => None,
    }
}
fn tail_chars(text: &str, n: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    if chars.len() > n { chars[chars.len() - n..].iter().collect() }
    else { text.to_string() }
}
fn watchdog_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let entries = lst(get(inp, "entries"));
    let idx = if parts.len() == 3 {
        parse_int(Some(&json!(parts[2])), Some(-1)).unwrap_or(-1)
    } else { -1 };
    let action = if parts.len() == 3 { parts[1] } else { "" };
    if (action != "toggle" && action != "fixnet") || idx < 0
        || idx as usize >= entries.len() {
        return json!({"ok": false,
            "action": if action.is_empty() { Value::Null } else { json!(action) },
            "text": "列表已过期，请重新打开菜单 19（本月流量）。",
            "calls": ["answer", "edit"]});
    }
    let entry = d(Some(&entries[idx as usize]));
    let ev = Value::Object(entry);
    let host = or_val(&[get(inp, "host"), get(&ev, "host"), get(&ev, "ip")],
        Value::Null);
    if !truthy(Some(&host)) {
        return json!({"ok": false, "action": action,
            "text": "这台没有公网 IP 或未配置 SSH 密钥。", "alert": true,
            "calls": ["answer"]});
    }
    let name = s(Some(&or_val(&[get(&ev, "name"), get(&ev, "ip")],
        json!("实例"))));
    let result = d(get(inp, "result"));
    let rv = Value::Object(result);
    let (done, ok) = if action == "fixnet" {
        if matches!(stage(inp).as_deref(), Some("watchdog" | "remote" | "value")) {
            (format!("❌ 修复失败：{}",
                tail_chars(&err_text(inp, "修复失败"), 200)), false)
        } else if parse_int(get(&rv, "code"), Some(0)).unwrap_or(0) != 0 {
            let tail = s(Some(&or_val(&[get(&rv, "err"), get(&rv, "out")],
                json!(""))));
            (format!("❌ 修复失败：{}", tail_chars(&tail, 200)), false)
        } else {
            (format!("✅ {} 网络配置已修复。", name), true)
        }
    } else {
        let enabled = truthy(Some(&or_val(
            &[get(&ev, "guard_enabled"), get(&ev, "enabled")], json!(false))));
        if matches!(stage(inp).as_deref(), Some("watchdog" | "remote" | "value")) {
            (format!("❌ {}", err_text(inp, "操作失败")), false)
        } else {
            let act = s(Some(&or_val(&[get(&rv, "action")],
                json!(if enabled { "disabled" } else { "installed" }))));
            let mut done = wd_message(&act).unwrap_or("操作完成").to_string();
            if ["installed", "upgraded", "enabled"].contains(&act.as_str())
                && get(&rv, "test") == Some(&json!(false)) {
                done += "（测试推送没发出去，请检查 Bark 配置）";
            }
            (done, true)
        }
    };
    if truthy(get(inp, "refresh_error")) {
        return json!({"ok": ok, "action": action,
            "text": format!("{}\n刷新失败，请重新打开菜单 19（本月流量）。", done),
            "calls": ["answer", "edit", "remote", "refresh"]});
    }
    if let Some(Value::Array(fresh)) = get(inp, "fresh") {
        let mut inp2 = d(Some(inp));
        inp2.insert("entries".into(), Value::Array(fresh.clone()));
        let inp2v = Value::Object(inp2);
        return json!({"ok": ok, "action": action,
            "text": format!("{}\n\n{}", done, s(Some(&fmt_traffic(&inp2v)["text"]))),
            "entries": fresh,
            "keyboard": traffic_keyboard(&inp2v)["keyboard"],
            "calls": ["answer", "edit", "remote", "store", "edit"]});
    }
    json!({"ok": ok, "action": action, "text": done,
        "calls": ["answer", "edit", "remote"]})
}

fn handle_cost(inp: &Value) -> Value {
    let results = lst(Some(&or_val(&[get(inp, "results"), get(inp, "entries")],
        json!([]))));
    let months = parse_int(get(inp, "months"), Some(3)).unwrap_or(3);
    let text = if results.is_empty() && profile_names(inp).is_empty() {
        "没有配置任何账号。".to_string()
    } else {
        let mut lines = vec![format!("💰 近 {} 个月总花费（{} 个账号）：",
            months, results.len())];
        let mut grand = 0.0;
        let mut currency = "SGD".to_string();
        for e in &results {
            let e = d(Some(e));
            let ev = Value::Object(e);
            let label = s(Some(&or_val(&[get(&ev, "label"), get(&ev, "profile")],
                json!("?"))));
            if get(&ev, "total").map(|v| v.is_null()).unwrap_or(true) {
                lines.push(format!("• {}：查询失败", label));
            } else {
                currency = s(Some(&or_val(&[get(&ev, "currency")],
                    json!(currency.clone()))));
                grand += num(get(&ev, "total"), 0.0);
                lines.push(format!("• {}：{} {}", label,
                    fmt2(get(&ev, "total")), currency));
            }
        }
        lines.push(String::new());
        lines.push(format!("合计：{:.2} {}", grand, currency));
        lines.join("\n")
    };
    json!({"ok": true, "text": text, "keyboard": [[btn("返回", "o:menu")]],
        "calls": ["usage", "reply"]})
}
fn handle_monthly(inp: &Value) -> Value {
    let entries = lst(get(inp, "entries"));
    let mut month = s(Some(&or_val(&[get(inp, "now_month"), get(inp, "month")],
        json!("本月"))));
    for e in &entries {
        let e = d(Some(e));
        if truthy(e.get("month")) { month = s(e.get("month")); break; }
    }
    let text = if entries.is_empty() && profile_names(inp).is_empty() {
        "没有配置任何账号。".to_string()
    } else {
        let mut lines = vec![format!("💰 本月消费（{}，{} 个账号）：",
            month, entries.len())];
        let mut grand = 0.0;
        let mut currency = "SGD".to_string();
        for e in &entries {
            let e = d(Some(e));
            let ev = Value::Object(e);
            let label = s(Some(&or_val(&[get(&ev, "label"), get(&ev, "profile")],
                json!("?"))));
            if truthy(get(&ev, "error")) {
                lines.push(format!("• {}：查询失败", label));
                continue;
            }
            currency = s(Some(&or_val(&[get(&ev, "currency")], json!("SGD"))));
            let cost = num(get(&ev, "cost"), 0.0);
            grand += cost;
            let budget = num(get(&ev, "budget"), 0.0);
            let status = if budget > 0.0 {
                if cost > budget { " ⚠️ 已超预算" } else { " ✅ 未超预算" }
            } else { "" };
            lines.push(format!("• {}：{:.2} {}（预算 {:.2}）{}",
                label, cost, currency, budget, status));
            let regions = lst(get(&ev, "regions"));
            if !regions.is_empty() {
                lines.push(format!("  订阅区域：{}", regions.iter()
                    .map(|r| s(Some(r))).collect::<Vec<_>>().join("、")));
            }
            if get(&ev, "invoices_available").is_some()
                && !truthy(get(&ev, "invoices_available")) {
                lines.push("  发票：暂无发票记录/不可用".into());
            }
            for inv in lst(get(&ev, "invoices")) {
                let inv = d(Some(&inv));
                let iv = Value::Object(inv);
                let unpaid = if truthy(get(&iv, "unpaid")) {
                    "⚠️ 未缴".to_string()
                } else {
                    s(Some(&or_val(&[get(&iv, "status")], json!("—"))))
                };
                lines.push(format!("  发票 {} {}：{} {} {}",
                    s(Some(&or_val(&[get(&iv, "date")], json!("?")))),
                    s(Some(&or_val(&[get(&iv, "number")], json!("?")))),
                    fmt2(get(&iv, "amount")),
                    s(Some(&or_val(&[get(&iv, "currency")],
                        json!(currency.clone())))), unpaid));
            }
        }
        lines.push(String::new());
        lines.push(format!("合计：{:.2} {}", grand, currency));
        lines.join("\n")
    };
    json!({"ok": true, "text": text, "keyboard": [[btn("返回", "o:menu")]],
        "calls": ["collect", "reply"]})
}
fn cost_profiles(inp: &Value) -> Value {
    let displays = d(get(inp, "displays"));
    let out: Vec<Value> = profile_names(inp).iter().map(|p| json!({
        "name": p,
        "display": s(Some(&or_val(&[displays.get(p)], json!(p.clone()))))}))
        .collect();
    json!({"ok": true, "profiles": out})
}
fn fmt_cost_guard(inp: &Value) -> Value {
    let cfg = d(get(inp, "cfg"));
    let cv = Value::Object(cfg);
    let enabled = truthy(get(&cv, "enabled"));
    let mut lines = vec!["🛡️ 费用熔断：".to_string(), String::new(),
        format!("状态：{}", if enabled { "✅ 已启用" } else { "⬜ 未启用" }),
        format!("检查间隔：{} 小时", s(Some(&or_val(
            &[get(&cv, "interval_hours"), get(&cv, "interval")], json!(1))))),
        format!("动作：{}", s(Some(&or_val(
            &[get(&cv, "action_label"), get(&cv, "action")],
            json!("alert_stop"))))),
        format!("范围：{}", s(Some(&or_val(&[get(&cv, "scope")],
            json!("paid_only"))))),
        format!("停止方式：{}", s(Some(&or_val(
            &[get(&cv, "stop_mode"), get(&cv, "stop")],
            json!("downscale_delete"))))),
        format!("保护机最后处理：{}", if truthy(Some(&or_val(
            &[get(&cv, "protected_last")], json!(true)))) { "是" } else { "否" }),
        format!("降配深度：{}", s(Some(&or_val(&[get(&cv, "depth")],
            json!("release"))))),
        format!("释放保留 IP：{}", if truthy(get(&cv, "release_reserved")) {
            "是" } else { "否" }),
        format!("删除孤儿启动盘：{}", if truthy(get(&cv, "delete_volumes")) {
            "是" } else { "否" })];
    let thresholds = d(get(&cv, "thresholds"));
    for p in profile_names(inp) {
        lines.push(format!("• {}：阈值 {} SGD", label_of(inp, &p),
            fmt2(thresholds.get(&p))));
    }
    lines.push(format!("受保护实例：{} 台",
        parse_int(get(inp, "env_count"), Some(0)).unwrap_or(0)));
    if truthy(get(&cv, "last_checked")) {
        let last: String = s(get(&cv, "last_checked")).chars().take(19).collect();
        lines.push(format!("上次检查：{}", last.replace('T', " ")));
    }
    lines.push(String::new());
    lines.push("注：熔断先降配、仍超额才删除，保护机最后处理。".into());
    json!({"ok": true, "text": lines.join("\n")})
}
fn cost_guard_keyboard(cfg: &Map<String, Value>) -> Value {
    let enabled = truthy(cfg.get("enabled"));
    json!([[btn(if enabled { "关闭费用熔断" } else { "开启费用熔断" },
        "cg:toggle")], [btn("立即检查", "cg:check")],
        [btn("返回", "o:menu")]])
}
fn handle_cost_guard(inp: &Value) -> Value {
    let mut cfg = d(get(inp, "cfg"));
    let mut calls = vec!["load"];
    if truthy(get(inp, "chat")) {
        cfg.insert("chat".into(), get(inp, "chat").cloned().unwrap());
        calls.push("save");
    }
    calls.push("reply");
    json!({"ok": true, "cfg": cfg, "text": fmt_cost_guard(inp)["text"],
        "keyboard": cost_guard_keyboard(&cfg), "calls": calls})
}
fn cost_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 { parts[1] } else { "" };
    let mut cfg = d(get(inp, "cfg"));
    let profiles = profile_names(inp);
    let finish = |inp: &Value, cfg: &Map<String, Value>, action: &str,
                  text: Option<String>, confirm: Option<String>| -> Value {
        let mut inp2 = d(Some(inp));
        inp2.insert("cfg".into(), Value::Object(cfg.clone()));
        let mut out = json!({"ok": true, "action": action, "cfg": cfg,
            "text": text.unwrap_or_else(|| s(Some(
                &fmt_cost_guard(&Value::Object(inp2))["text"]))),
            "keyboard": cost_guard_keyboard(cfg),
            "calls": ["save", "handle"]});
        if let Some(confirm) = confirm {
            if let Value::Object(ref mut o) = out {
                o.insert("confirm".into(), json!(confirm));
                o.insert("keyboard".into(),
                    json!([[btn("确认", &confirm)], [btn("取消", "cg:menu")]]));
                o.insert("calls".into(), json!(["handle"]));
            }
        }
        out
    };
    let param_error = |cfg: &Map<String, Value>, action: &str| -> Value {
        json!({"ok": false, "action": action, "cfg": cfg,
            "text": "参数错误，请重新打开菜单。", "calls": ["answer"]})
    };
    if stage(inp).as_deref() == Some("value") {
        return json!({"ok": false, "action": action, "cfg": cfg,
            "text": format!("❌ {}", err_text(inp, "参数错误")),
            "calls": ["answer"]});
    }
    match action {
        "menu" => return handle_cost_guard(inp),
        "toggle" => {
            if truthy(cfg.get("enabled")) {
                cfg.insert("enabled".into(), json!(false));
                return finish(inp, &cfg, action, None, None);
            }
            return finish(inp, &cfg, action,
                Some("开启费用熔断后，超额实例会被自动降配/删除，确认开启？".into()),
                Some("cg:yes:enable".into()));
        }
        "yes" if parts.len() == 3 => {
            match parts[2] {
                "enable" => { cfg.insert("enabled".into(), json!(true));
                    cfg.insert("acknowledged".into(), json!(true)); }
                "orderdelete" => { cfg.insert("stop_mode".into(), json!("delete")); }
                "protectedlast" => { cfg.insert("protected_last".into(), json!(false)); }
                "scope" => { cfg.insert("scope".into(), json!("include_free")); }
                "release" => { cfg.insert("release_reserved".into(), json!(true)); }
                "delvol" => { cfg.insert("delete_volumes".into(), json!(true)); }
                _ => return param_error(&cfg, action),
            }
            return finish(inp, &cfg, action, None, None);
        }
        "interval" => {
            let cur = num(Some(&or_val(&[cfg.get("interval_hours"),
                cfg.get("interval")], json!(1))), 0.0);
            let cycle = [1, 3, 6, 12, 24];
            let mut nxt = cycle[0];
            for v in cycle { if (v as f64) > cur { nxt = v; break; } }
            cfg.insert("interval_hours".into(), json!(nxt));
            return finish(inp, &cfg, action, None, None);
        }
        "action" => {
            let nxt = if s(cfg.get("action")) == "alert_only" {
                "stop" } else { "alert_only" };
            cfg.insert("action".into(), json!(nxt));
            return finish(inp, &cfg, action, None, None);
        }
        "order" => {
            let cur = s(Some(&or_val(&[cfg.get("stop_mode"), cfg.get("stop")],
                json!("downscale_delete"))));
            let order = ["downscale", "downscale_delete", "delete"];
            let nxt = match order.iter().position(|x| *x == cur) {
                Some(i) => order[(i + 1) % order.len()],
                None => order[0],
            };
            if nxt == "delete" && truthy(cfg.get("enabled")) {
                return finish(inp, &cfg, action,
                    Some("改为直接删除后，超额实例会被直接删除，确认？".into()),
                    Some("cg:yes:orderdelete".into()));
            }
            cfg.insert("stop_mode".into(), json!(nxt));
            return finish(inp, &cfg, action, None, None);
        }
        "protectedlast" => {
            if truthy(Some(&or_val(&[cfg.get("protected_last")], json!(true)))) {
                if truthy(cfg.get("enabled")) {
                    return finish(inp, &cfg, action,
                        Some("取消保护机最后处理后，保护机可能先被处理，确认？".into()),
                        Some("cg:yes:protectedlast".into()));
                }
                cfg.insert("protected_last".into(), json!(false));
            } else {
                cfg.insert("protected_last".into(), json!(true));
            }
            return finish(inp, &cfg, action, None, None);
        }
        "scope" => {
            if s(Some(&or_val(&[cfg.get("scope")], json!("paid_only"))))
                == "include_free" {
                cfg.insert("scope".into(), json!("paid_only"));
                return finish(inp, &cfg, action, None, None);
            }
            return finish(inp, &cfg, action,
                Some("范围改为含免费实例后，免费实例也可能被处理，确认？".into()),
                Some("cg:yes:scope".into()));
        }
        "release" | "delvol" => {
            let key = if action == "release" {
                "release_reserved" } else { "delete_volumes" };
            if truthy(cfg.get(key)) {
                cfg.insert(key.into(), json!(false));
                return finish(inp, &cfg, action, None, None);
            }
            return finish(inp, &cfg, action,
                Some("确认开启该清理选项？".into()),
                Some(format!("cg:yes:{}", action)));
        }
        "threshold" if parts.len() == 3 => {
            let idx = parse_int(Some(&json!(parts[2])), Some(-1)).unwrap_or(-1);
            if idx < 0 || idx as usize >= profiles.len() {
                return param_error(&cfg, action);
            }
            let mut thresholds = d(cfg.get("thresholds"));
            let cur = num(thresholds.get(&profiles[idx as usize]), 0.0);
            let presets = [0.5f64, 1.0, 2.0, 5.0, 10.0];
            let mut nxt = presets[0];
            for v in presets { if v > cur { nxt = v; break; } }
            thresholds.insert(profiles[idx as usize].clone(), json!(nxt));
            cfg.insert("thresholds".into(), Value::Object(thresholds));
            return finish(inp, &cfg, action, None, None);
        }
        "check" => {
            let result = d(get(inp, "check_result"));
            let rv = Value::Object(result);
            if !truthy(get(&rv, "checked")) {
                return finish(inp, &cfg, action,
                    Some("本次检查已跳过。".into()), None);
            }
            let mut details = vec![];
            for item in lst(get(&rv, "details")) {
                let item = d(Some(&item));
                let iv = Value::Object(item);
                details.push(format!("{} {} {}",
                    s(Some(&or_val(&[get(&iv, "label")], json!("?")))),
                    fmt2(get(&iv, "cost")),
                    s(Some(&or_val(&[get(&iv, "currency")], json!("SGD"))))));
            }
            let count = parse_int(get(&rv, "count"),
                Some(details.len() as i64)).unwrap_or(0);
            let mut done = format!("检查完成（{} 个账号）", count);
            if !details.is_empty() {
                done += &format!("：{}", details.join("；"));
            }
            return finish(inp, &cfg, action, Some(done), None);
        }
        _ => {}
    }
    param_error(&cfg, action)
}

fn inbox_keyboard(inp: &Value) -> Value {
    let enabled = truthy(get(inp, "enabled"));
    json!({"ok": true, "keyboard": [
        [btn("新建地址", "mb:new"), btn("查看邮件", "mb:mails")],
        [btn("我的地址", "mb:addrs"),
         btn(if enabled { "关闭通知" } else { "开启通知" }, "mb:toggle_notify")],
        [btn("Oracle 菜单", "o:menu")]]})
}
fn inbox_back(_inp: &Value) -> Value {
    json!({"ok": true, "keyboard": [[btn("返回收信邮箱", "mb:menu")],
        [btn("Oracle 菜单", "o:menu")]]})
}
fn inbox_domains(inp: &Value) -> Value {
    let cfg = d(get(inp, "cfg"));
    let raw = or_val(&[get(inp, "domains"), cfg.get("domains")], json!([]));
    let items: Vec<Value> = match &raw {
        Value::String(x) => x.split(',').map(|v| json!(v)).collect(),
        Value::Array(a) => a.clone(),
        _ => vec![],
    };
    let out: Vec<Value> = items.iter()
        .map(|i| s(Some(i)).trim().to_string())
        .filter(|v| !v.is_empty()).map(|v| json!(v)).collect();
    json!({"ok": true, "domains": out})
}
fn inbox_items(inp: &Value) -> Value {
    let result = get(inp, "result");
    let mut keys = lst(get(inp, "keys"));
    if keys.is_empty() { keys = vec![json!("results"), json!("items"), json!("data")]; }
    let mut items: Vec<Value> = vec![];
    match result {
        Some(Value::Array(a)) => items = a.clone(),
        Some(Value::Object(o)) => {
            for k in &keys {
                if let Some(Value::Array(a)) = o.get(&s(Some(k))) {
                    items = a.clone();
                    break;
                }
            }
        }
        _ => {}
    }
    let items: Vec<Value> = items.into_iter()
        .filter(|i| matches!(i, Value::Object(_))).collect();
    json!({"ok": true, "items": items})
}
fn inbox_address(inp: &Value) -> Value {
    let item = get(inp, "item");
    if let Some(Value::String(x)) = item {
        return json!({"ok": true, "address": x});
    }
    let item = d(item);
    let iv = Value::Object(item);
    let addr = or_val(&[get(&iv, "address"), get(&iv, "email")], Value::Null);
    if truthy(Some(&addr)) {
        return json!({"ok": true, "address": s(Some(&addr))});
    }
    let name = s(Some(&or_val(&[get(&iv, "name")], json!("?"))));
    let domain = s(get(&iv, "domain"));
    json!({"ok": true, "address": if domain.is_empty() { name }
        else { format!("{}@{}", name, domain) }})
}
fn inbox_id(inp: &Value) -> Value {
    let item = d(get(inp, "item"));
    json!({"ok": true, "id": or_val(&[item.get("id"), item.get("address_id")],
        Value::Null)})
}
fn md_code(inp: &Value) -> Value {
    let text = s(get(inp, "text")).replace('`', "");
    let text = text.trim().to_string();
    json!({"ok": true, "text": if text.is_empty() { String::new() }
        else { format!("```\n{}\n```", text) }})
}
fn inbox_qr(inp: &Value) -> Value {
    let text = s(get(inp, "text"));
    if !truthy(get(inp, "message")) || text.is_empty() {
        return json!({"ok": true, "sent": false, "calls": []});
    }
    if stage(inp).as_deref() == Some("qr") {
        return json!({"ok": false, "sent": false,
            "logs": [format!("二维码发送失败：{}", err_text(inp, "qr error"))],
            "calls": ["qr"]});
    }
    json!({"ok": true, "sent": true, "caption": s(get(inp, "caption")),
        "calls": ["reply_photo"]})
}
fn inbox_notify_chat(inp: &Value) -> Value {
    let chat = get(inp, "chat");
    let (chat_id, chat_type) = match chat {
        Some(Value::Object(_)) => (get(chat.unwrap(), "id").cloned(),
            get(chat.unwrap(), "type").cloned()),
        other => (other.cloned(), get(inp, "type").cloned()),
    };
    let cid = parse_int(chat_id.as_ref(), None);
    let uid = parse_int(get(inp, "user"), None);
    if cid.is_none() || uid.is_none()
        || s(chat_type.as_ref()) != "private" || cid != uid {
        return json!({"ok": true, "chat": Value::Null});
    }
    let allowed = lst(get(inp, "allowed"));
    let allowed_ids: Vec<Option<i64>> = allowed.iter()
        .map(|a| parse_int(Some(a), None)).collect();
    if !allowed.is_empty() && !allowed_ids.contains(&cid) {
        return json!({"ok": true, "chat": Value::Null});
    }
    json!({"ok": true, "chat": cid})
}
fn private_chat(inp: &Value) -> Value {
    let chat = get(inp, "chat");
    let ctype = match chat {
        Some(Value::Object(_)) => s(get(chat.unwrap(), "type")),
        _ => s(get(inp, "type")),
    };
    json!({"ok": true, "private": ctype == "private"})
}
fn handle_inbox(inp: &Value) -> Value {
    if !truthy(Some(&or_val(&[get(inp, "private")], json!(true)))) {
        return json!({"ok": false, "action": "private_only",
            "text": "收信邮箱只能在私聊里使用。",
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["reply"]});
    }
    let mut cfg = d(get(inp, "cfg"));
    let mut calls: Vec<&str> = vec![];
    let mut logs: Vec<Value> = vec![];
    if truthy(get(inp, "notify_chat")) {
        cfg.insert("chat".into(), get(inp, "notify_chat").cloned().unwrap());
        calls.push("update_chat");
        if truthy(get(inp, "save_error")) {
            logs.push(json!("保存通知 chat 失败"));
        }
    }
    let configured = match get(inp, "configured") {
        Some(v) if !v.is_null() => truthy(Some(v)),
        _ => truthy(cfg.get("configured"))
            || !lst(Some(&inbox_domains(inp)["domains"])).is_empty(),
    };
    if matches!(stage(inp).as_deref(), Some("inbox" | "value")) {
        calls.push("reply");
        return json!({"ok": false, "action": "error", "cfg": cfg,
            "text": format!("❌ {}", err_text(inp, "收信邮箱不可用")),
            "keyboard": inbox_back(inp)["keyboard"], "logs": logs,
            "calls": calls});
    }
    if !configured {
        calls.push("reply");
        return json!({"ok": false, "action": "not_configured", "cfg": cfg,
            "text": "收信邮箱尚未配置，请先在面板里完成配置。",
            "keyboard": inbox_back(inp)["keyboard"], "logs": logs,
            "calls": calls});
    }
    let domains = inbox_domains(inp)["domains"].clone();
    let enabled = truthy(Some(&or_val(&[cfg.get("notify_enabled"),
        cfg.get("enabled"), get(inp, "enabled")], json!(false))));
    let domain_text = if lst(Some(&domains)).is_empty() {
        "未配置".to_string()
    } else {
        lst(Some(&domains)).iter().map(|v| s(Some(v)))
            .collect::<Vec<_>>().join("、")
    };
    let lines = vec!["📬 收信邮箱".to_string(), String::new(),
        format!("域名：{}", domain_text),
        format!("新邮件通知：{}", if enabled { "开" } else { "关" }),
        String::new(), "注：验证码邮件会自动识别并推送。".into()];
    calls.push("store");
    calls.push("reply");
    json!({"ok": true, "action": "menu", "cfg": cfg, "domains": domains,
        "notify_enabled": enabled, "text": lines.join("\n"),
        "keyboard": inbox_keyboard(&json!({"enabled": enabled}))["keyboard"],
        "logs": logs, "calls": calls})
}
fn inbox_create(inp: &Value) -> Value {
    if matches!(stage(inp).as_deref(), Some("inbox" | "value")) {
        return json!({"ok": false, "action": "create_failed",
            "text": format!("❌ 创建地址失败：{}", err_text(inp, "未知错误")),
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["create"]});
    }
    let result = d(get(inp, "result"));
    let address = s(Some(&or_val(&[result.get("address"), get(inp, "address")],
        json!(format!("user@{}", s(Some(&or_val(&[get(inp, "domain")],
            json!("example.com")))))))));
    let text = format!("✅ 已创建地址：\n{}",
        s(Some(&md_code(&json!({"text": address}))["text"])));
    json!({"ok": true, "action": "created", "address": address,
        "text": text, "parse_mode": "Markdown",
        "keyboard": inbox_back(inp)["keyboard"],
        "qr": {"text": address, "caption": address},
        "calls": ["create", "reply", "qr"]})
}
fn mail_code(mail: &Map<String, Value>) -> String {
    s(Some(&or_val(&[mail.get("code"), mail.get("verification_code")],
        json!("")))).trim().to_string()
}
fn inbox_mails(inp: &Value) -> Value {
    if matches!(stage(inp).as_deref(), Some("inbox" | "value")) {
        return json!({"ok": false, "action": "mails_failed",
            "text": format!("❌ 查询邮件失败：{}", err_text(inp, "未知错误")),
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["list"]});
    }
    let mails: Vec<Map<String, Value>> = lst(get(inp, "mails")).iter()
        .take(10).map(|m| d(Some(m))).collect();
    if mails.is_empty() {
        return json!({"ok": true, "action": "mails_empty", "text": "暂无邮件。",
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["list"]});
    }
    let mut lines = vec![format!("📬 最近邮件（{} 封）：", mails.len())];
    let mut first_code = String::new();
    for m in &mails {
        let mv = Value::Object(m.clone());
        let code = mail_code(m);
        if !code.is_empty() && first_code.is_empty() {
            first_code = code.clone();
        }
        lines.push(String::new());
        if !code.is_empty() {
            lines.push(format!("验证码：{}", esc(Some(&json!(code.clone())))));
            lines.push(s(Some(&md_code(&json!({"text": code}))["text"])));
        }
        lines.push(format!("来源：{}", esc(Some(&or_val(
            &[get(&mv, "source"), get(&mv, "from")], json!("?"))))));
        lines.push(format!("主题：{}", esc(Some(&or_val(
            &[get(&mv, "subject")], json!("（无主题）"))))));
        lines.push(format!("地址：{}", esc(Some(
            &inbox_address(&json!({"item": mv.clone()}))["address"]))));
        if truthy(get(&mv, "time")) {
            let t: String = s(get(&mv, "time")).chars().take(19).collect();
            lines.push(format!("时间：{}", t.replace('T', " ")));
        }
        let preview = s(get(&mv, "preview")).trim().to_string();
        if !preview.is_empty() && code.is_empty() {
            let p: String = preview.chars().take(200).collect();
            lines.push(esc(Some(&json!(p))));
        }
    }
    let mut out = json!({"ok": true, "action": "mails",
        "text": lines.join("\n"), "parse_mode": "Markdown",
        "keyboard": inbox_back(inp)["keyboard"], "calls": ["list", "reply"]});
    if !first_code.is_empty() {
        if let Value::Object(ref mut o) = out {
            o.insert("qr".into(), json!({"text": first_code,
                "caption": first_code}));
            o.insert("calls".into(), json!(["list", "reply", "qr"]));
        }
    }
    out
}
fn inbox_addrs(inp: &Value) -> Value {
    if matches!(stage(inp).as_deref(), Some("inbox" | "value")) {
        return json!({"ok": false, "action": "addrs_failed",
            "text": format!("❌ 查询地址失败：{}", err_text(inp, "未知错误")),
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["list"]});
    }
    let addresses: Vec<Value> = lst(get(inp, "addresses")).into_iter()
        .take(20).collect();
    if addresses.is_empty() {
        return json!({"ok": true, "action": "addrs_empty", "addresses": [],
            "text": "暂无已创建地址。",
            "keyboard": inbox_back(inp)["keyboard"],
            "calls": ["list", "store"]});
    }
    let mut lines = vec![format!("📧 我的地址（{} 个）：", addresses.len()),
        String::new()];
    let mut rows = vec![];
    for (i, item) in addresses.iter().enumerate() {
        let addr = s(Some(&inbox_address(&json!({"item": item}))["address"]));
        lines.push(format!("• `{}`", addr.replace('`', "")));
        rows.push(json!([btn(&format!("删除 {}", addr),
            &format!("mb:deladdr:{}", i))]));
    }
    rows.push(json!([btn("返回收信邮箱", "mb:menu")]));
    rows.push(json!([btn("Oracle 菜单", "o:menu")]));
    json!({"ok": true, "action": "addrs", "addresses": addresses,
        "text": lines.join("\n"), "parse_mode": "Markdown",
        "keyboard": rows, "calls": ["list", "store", "reply"]})
}
fn inbox_callback(inp: &Value) -> Value {
    if !truthy(Some(&or_val(&[get(inp, "private")], json!(true)))) {
        return json!({"ok": false, "action": "private_only",
            "text": "收信邮箱只能在私聊里使用。",
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]});
    }
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 { parts[1] } else { "" };
    let mut cfg = d(get(inp, "cfg"));
    let domains = lst(Some(&inbox_domains(inp)["domains"]));
    let mut addresses = lst(get(inp, "addresses"));
    if action == "menu" { return handle_inbox(inp); }
    if action == "new" && parts.len() == 2 {
        let configured = match get(inp, "configured") {
            Some(v) if !v.is_null() => truthy(Some(v)),
            _ => true,
        };
        if !configured {
            let mut inp2 = d(Some(inp));
            inp2.insert("configured".into(), json!(false));
            return handle_inbox(&Value::Object(inp2));
        }
        if domains.len() > 1 {
            let mut rows: Vec<Value> = domains.iter().enumerate().map(|(i, dom)| {
                json!([btn(&s(Some(dom)), &format!("mb:new:{}", i))])
            }).collect();
            rows.push(json!([btn("返回收信邮箱", "mb:menu")]));
            return json!({"ok": true, "action": "pick_domain",
                "domains": domains, "text": "请选择域名：", "keyboard": rows,
                "calls": ["store", "edit"]});
        }
        let mut inp2 = d(Some(inp));
        inp2.insert("domain".into(),
            domains.first().cloned().unwrap_or(Value::Null));
        return inbox_create(&Value::Object(inp2));
    }
    if action == "new" && parts.len() == 3 {
        let idx = parse_int(Some(&json!(parts[2])), Some(-1)).unwrap_or(-1);
        if idx < 0 || idx as usize >= domains.len() {
            return json!({"ok": false, "action": "param_error",
                "text": "参数错误，请重新打开收信邮箱。",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]});
        }
        let mut inp2 = d(Some(inp));
        inp2.insert("domain".into(), domains[idx as usize].clone());
        return inbox_create(&Value::Object(inp2));
    }
    if action == "mails" { return inbox_mails(inp); }
    if action == "addrs" { return inbox_addrs(inp); }
    if (action == "deladdr" || action == "deladdr_yes") && parts.len() == 3 {
        let idx = parse_int(Some(&json!(parts[2])), Some(-1)).unwrap_or(-1);
        if idx < 0 || idx as usize >= addresses.len() {
            return json!({"ok": false, "action": "addr_gone",
                "text": "该地址已不存在，请刷新列表。",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]});
        }
        let addr = s(Some(&inbox_address(
            &json!({"item": addresses[idx as usize]}))["address"]));
        if action == "deladdr" {
            return json!({"ok": true, "action": "del_confirm",
                "address": addr, "text": format!("确认删除地址 {}？", addr),
                "keyboard": [[btn("确认删除",
                    &format!("mb:deladdr_yes:{}", idx))],
                    [btn("取消", "mb:addrs")]], "calls": ["edit"]});
        }
        if matches!(stage(inp).as_deref(), Some("inbox" | "value")) {
            return json!({"ok": false, "action": "addr_delete_failed",
                "text": format!("❌ 删除地址失败：{}", err_text(inp, "未知错误")),
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["delete"]});
        }
        let removed = addresses.remove(idx as usize);
        return json!({"ok": true, "action": "deleted", "address": addr,
            "removed_id": inbox_id(&json!({"item": removed}))["id"],
            "addresses": addresses,
            "text": format!("🗑️ 已删除地址 {}。", addr),
            "keyboard": inbox_back(inp)["keyboard"],
            "calls": ["delete", "edit"]});
    }
    if action == "toggle_notify" {
        let enabled = !truthy(Some(&or_val(&[cfg.get("notify_enabled"),
            cfg.get("enabled")], json!(false))));
        cfg.insert("notify_enabled".into(), json!(enabled));
        let mut calls = vec!["update_enabled"];
        if enabled && truthy(get(inp, "notify_chat")) {
            cfg.insert("chat".into(), get(inp, "notify_chat").cloned().unwrap());
            calls.push("update_chat");
        }
        let mut inp2 = d(Some(inp));
        inp2.insert("cfg".into(), Value::Object(cfg.clone()));
        inp2.insert("enabled".into(), json!(enabled));
        let mut out = handle_inbox(&Value::Object(inp2));
        if let Value::Object(ref mut o) = out {
            o.insert("cfg".into(), Value::Object(cfg));
            let mut all: Vec<Value> = calls.iter().map(|c| json!(c)).collect();
            all.extend(lst(o.get("calls")));
            o.insert("calls".into(), Value::Array(all));
        }
        return out;
    }
    if matches!(stage(inp).as_deref(), Some("inbox" | "value")) {
        return json!({"ok": false, "action": "error",
            "text": format!("❌ {}", err_text(inp, "收信邮箱不可用")),
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]});
    }
    json!({"ok": false, "action": "param_error",
        "text": "参数错误，请重新打开收信邮箱。",
        "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]})
}
fn inbox_poll(inp: &Value) -> Value {
    let mut logs: Vec<Value> = vec![];
    let mut calls: Vec<&str> = vec![];
    if truthy(get(inp, "cfg_before_error")) {
        logs.push(json!("读取收信配置失败"));
    }
    if matches!(stage(inp).as_deref(), Some("inbox" | "value"))
        && truthy(get(inp, "poll_error")) {
        logs.push(json!(format!("收信轮询失败：{}", err_text(inp, "未知错误"))));
        return json!({"ok": false, "sent": 0, "logs": logs, "calls": ["poll"]});
    }
    let mails: Vec<Map<String, Value>> = lst(get(inp, "mails")).iter()
        .map(|m| d(Some(m))).collect();
    if mails.is_empty() {
        return json!({"ok": true, "sent": 0, "logs": logs, "calls": ["poll"]});
    }
    let cfg = d(get(inp, "cfg"));
    if truthy(get(inp, "cfg_error")) {
        logs.push(json!("读取收信配置失败"));
        return json!({"ok": false, "sent": 0, "logs": logs, "calls": ["poll"]});
    }
    if !truthy(Some(&or_val(&[cfg.get("notify_enabled"), cfg.get("enabled"),
        get(inp, "enabled")], json!(false)))) {
        return json!({"ok": true, "sent": 0, "logs": logs, "calls": ["poll"]});
    }
    let before = d(get(inp, "cfg_before"));
    let chat = parse_int(Some(&or_val(&[get(inp, "chat"), cfg.get("chat"),
        before.get("chat")], Value::Null)), None);
    let allowed: Vec<Option<i64>> = lst(get(inp, "allowed")).iter()
        .map(|a| parse_int(Some(a), None)).collect();
    if chat.is_none() || (!allowed.is_empty() && !allowed.contains(&chat)) {
        logs.push(json!("收信通知 chat 未授权，已跳过"));
        return json!({"ok": true, "sent": 0, "logs": logs, "calls": ["poll"]});
    }
    let tg_results = d(get(inp, "tg_results"));
    let bark_results = d(get(inp, "bark_results"));
    let mut sent = 0i64;
    let mut advanced: Vec<Value> = vec![];
    for m in &mails {
        let mv = Value::Object(m.clone());
        let mid = get(&mv, "id").cloned().unwrap_or(Value::Null);
        let code = mail_code(m);
        calls.push("tg_send");
        if !code.is_empty() { calls.push("tg_photo"); }
        calls.push("bark_send");
        let tg_ok = tg_results.get(&s(Some(&mid))).cloned().unwrap_or(json!(true));
        let bark_ok = bark_results.get(&s(Some(&mid))).cloned()
            .unwrap_or(json!(true));
        if !truthy(Some(&tg_ok)) && !truthy(Some(&bark_ok)) {
            logs.push(json!(format!("新邮件通知双通道失败：{}", s(Some(&mid)))));
            break;
        }
        sent += 1;
        if let Some(mid_int) = parse_int(Some(&mid), None) {
            if truthy(get(inp, "advance_error")) {
                logs.push(json!("推进收信游标失败"));
                break;
            }
            advanced.push(json!(mid_int));
            calls.push("advance");
        }
    }
    let mut all_calls = vec!["poll"];
    all_calls.extend(calls);
    json!({"ok": true, "sent": sent, "advanced": advanced,
        "logs": logs, "calls": all_calls})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "handle_quota" => handle_quota(inp),
        "quota_callback" => quota_callback(inp),
        "quota_account" => quota_account(inp),
        "quota_region" => quota_region(inp),
        "show_quota" => show_quota(inp),
        "fmt_traffic" => fmt_traffic(inp),
        "vnstat_missing" => vnstat_missing(inp),
        "fetch_traffic" => fetch_traffic(inp),
        "handle_traffic" => handle_traffic(inp),
        "traffic_keyboard" => traffic_keyboard(inp),
        "watchdog_callback" => watchdog_callback(inp),
        "handle_cost" => handle_cost(inp),
        "handle_monthly" => handle_monthly(inp),
        "cost_profiles" => cost_profiles(inp),
        "fmt_cost_guard" => fmt_cost_guard(inp),
        "handle_cost_guard" => handle_cost_guard(inp),
        "cost_callback" => cost_callback(inp),
        "inbox_keyboard" => inbox_keyboard(inp),
        "inbox_back" => inbox_back(inp),
        "inbox_domains" => inbox_domains(inp),
        "inbox_items" => inbox_items(inp),
        "inbox_address" => inbox_address(inp),
        "inbox_id" => inbox_id(inp),
        "md_code" => md_code(inp),
        "inbox_qr" => inbox_qr(inp),
        "inbox_notify_chat" => inbox_notify_chat(inp),
        "private_chat" => private_chat(inp),
        "handle_inbox" => handle_inbox(inp),
        "inbox_create" => inbox_create(inp),
        "inbox_mails" => inbox_mails(inp),
        "inbox_addrs" => inbox_addrs(inp),
        "inbox_callback" => inbox_callback(inp),
        "inbox_poll" => inbox_poll(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false, "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match req.get("op").and_then(|v| v.as_str()) {
        Some(o) => o.to_string(),
        None => fail("bad_input", "op required"),
    };
    let inp = req.get("input").cloned().unwrap_or(json!({}));
    if !matches!(inp, Value::Object(_)) {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quota_invalid() {
        let out = quota_callback(&json!({"data": "q:bad"}));
        assert_eq!(out["action"], json!("invalid_op"));
    }
    #[test]
    fn vnstat_missing_detect() {
        let out = vnstat_missing(&json!({"stderr": "vnstat: command not found"}));
        assert_eq!(out["missing"], json!(true));
    }
    #[test]
    fn inbox_code_block() {
        let out = md_code(&json!({"text": "`123456`"}));
        assert_eq!(out["text"], json!("```\n123456\n```"));
    }
    #[test]
    fn cost_toggle_confirm() {
        let out = cost_callback(&json!({"data": "cg:toggle", "cfg": {}}));
        assert_eq!(out["confirm"], json!("cg:yes:enable"));
    }
}
