// Batch117 pure logic core: scripts/oracle_traffic_guard (VERSION 3.56, zh).
// JSON stdin/stdout, schema_version=1. No network/file/env/system time.
use serde_json::{json, Map, Value};
use std::io::Read;

const VERSION: &str = "3.56";
const MODE: i64 = 0;
const LIMIT_GIB: i64 = 200;
const RATE_KBIT: i64 = 1600;
const STAGES: [i64; 4] = [100, 50, 20, 5];
const SOUNDS: [&str; 31] = [
    "alarm", "bell", "birdsong", "bloom", "calypso", "chime", "choo", "descent",
    "electronic", "fanfare", "glass", "gotosleep", "healthnotification", "horn",
    "ladder", "mailsent", "minuet", "multiwayinvitation", "newmail", "newsflash",
    "noir", "paymentsuccess", "shake", "sherwoodforest", "silence", "spell",
    "suspense", "telegraph", "tiptoes", "typewriters", "update",
];
const BARK_CONFIG_PATH: &str = "/etc/oracle-traffic-guard/bark.env";
const STATE_PATH: &str = "/var/lib/oracle-traffic-guard/state.json";
const LOG_PATH: &str = "/var/log/oracle-traffic-guard.log";
const CIRCUIT_PATH: &str = "/var/lib/oracle-traffic-guard/circuit.json";
const SELFHEAL_PATH: &str = "/usr/local/sbin/oracle-traffic-guard-selfheal.sh";
const BARK_SERVER: &str = "https://api.day.app";
const HEALTH_ESCALATE: i64 = 6;
const DNS_V4: [&str; 2] = ["1.1.1.1", "8.8.8.8"];
const DNS_V6: [&str; 2] = ["2606:4700:4700::1111", "2001:4860:4860::8888"];
const CHAIN: &str = "ORACLE_TRAFFIC_GUARD";
const PLACEHOLDERS: [&str; 7] = ["", "CHANGE_ME", "changeme", "your-device-key", "your_key", "xxx", "TODO"];
const IFACE_CANDIDATES: [&str; 6] = ["eth0", "ens3", "enp0s3", "enp1s0", "ens5", "wlan0"];

type Inp = Map<String, Value>;

fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) | Some(Value::Bool(false)) => false,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
        Some(Value::Bool(true)) => true,
    }
}
fn s(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(x)) => x.clone(),
        _ => String::new(),
    }
}
fn strip(v: Option<&Value>) -> String {
    s(v).trim().to_string()
}
fn num(v: Option<&Value>) -> Option<f64> {
    let f = match v {
        Some(Value::Number(n)) => n.as_f64()?,
        Some(Value::String(x)) => {
            let t = x.trim();
            if t.is_empty() || t.contains('_') {
                return None;
            }
            t.parse::<f64>().ok()?
        }
        _ => return None,
    };
    if f.is_finite() { Some(f) } else { None }
}
fn integer(v: Option<&Value>) -> Option<i64> {
    let f = num(v)?;
    if f == f.trunc() && f.abs() < 9.007_199_254_740_992e15 {
        Some(f as i64)
    } else {
        None
    }
}
fn d(v: Option<&Value>) -> Map<String, Value> {
    match v {
        Some(Value::Object(o)) => o.clone(),
        _ => Map::new(),
    }
}
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    }
}
fn round_n(x: f64, n: i32) -> f64 {
    let p = 10f64.powi(n);
    (x * p + 0.5).floor() / p
}
fn stage(inp: &Inp) -> String {
    strip(inp.get("error_stage"))
}
fn err_text(inp: &Inp, default: &str) -> String {
    let t = strip(inp.get("error"));
    if t.is_empty() { default.to_string() } else { t }
}
fn civil(epoch: i64) -> (i64, i64, i64, i64, i64, i64) {
    let days = epoch.div_euclid(86400);
    let secs = epoch.rem_euclid(86400);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let mut y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    if month <= 2 {
        y += 1;
    }
    (y, month, day, secs / 3600, (secs % 3600) / 60, secs % 60)
}
fn now_parts(now: Option<&Value>) -> (String, i64, i64) {
    if let Some(Value::Object(o)) = now {
        let y = integer(o.get("year")).unwrap_or(2026);
        let m = integer(o.get("month")).unwrap_or(12);
        let day = integer(o.get("day")).unwrap_or(25);
        let hh = integer(o.get("hour")).unwrap_or(0);
        let mm = integer(o.get("minute")).unwrap_or(0);
        let ss = integer(o.get("second")).unwrap_or(0);
        return (format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}", y, m, day, hh, mm, ss), y, m);
    }
    if let Some(Value::Number(_)) = now {
        if let Some(n) = num(now) {
            let (y, m, day, hh, mm, ss) = civil(n as i64);
            return (format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}", y, m, day, hh, mm, ss), y, m);
        }
    }
    let t = strip(now);
    if !t.is_empty() {
        let y = t.get(0..4).and_then(|x| x.parse::<i64>().ok()).unwrap_or(2026);
        let m = t.get(5..7).and_then(|x| x.parse::<i64>().ok()).unwrap_or(12);
        return (t.replace('T', " ").trim_end_matches('Z').to_string(), y, m);
    }
    ("2026-12-25 00:00:00".to_string(), 2026, 12)
}
fn valid_ipv4(t: &str) -> bool {
    let parts: Vec<&str> = t.split('.').collect();
    if parts.len() != 4 {
        return false;
    }
    parts.iter().all(|p| {
        !p.is_empty()
            && p.len() <= 3
            && p.chars().all(|c| c.is_ascii_digit())
            && !(p.len() > 1 && p.starts_with('0'))
            && p.parse::<i64>().map(|n| n <= 255).unwrap_or(false)
    })
}
fn valid_ipv6(t: &str) -> bool {
    if !t.contains(':') || t.contains(' ') || t.matches("::").count() > 1 {
        return false;
    }
    let mut body = t.to_string();
    if t.contains('.') {
        let idx = match t.rfind(':') {
            Some(i) => i,
            None => return false,
        };
        if !valid_ipv4(&t[idx + 1..]) {
            return false;
        }
        body = format!("{}:0:0", &t[..idx]);
    }
    let groups: Vec<&str> = if body.contains("::") {
        let mut it = body.splitn(2, "::");
        let left = it.next().unwrap_or("");
        let right = it.next().unwrap_or("");
        let g: Vec<&str> = left
            .split(':')
            .chain(right.split(':'))
            .filter(|x| !x.is_empty())
            .collect();
        if g.len() > 7 {
            return false;
        }
        g
    } else {
        let g: Vec<&str> = body.split(':').collect();
        if g.len() != 8 {
            return false;
        }
        g
    };
    groups.iter().all(|g| {
        (1..=4).contains(&g.len()) && g.chars().all(|c| c.is_ascii_hexdigit())
    })
}
fn valid_ip(t: &str) -> bool {
    valid_ipv4(t) || valid_ipv6(t)
}
fn present(src: &Map<String, Value>, name: &str) -> bool {
    if truthy(src.get(&format!("{}_present", name))) {
        return true;
    }
    match src.get(name) {
        Some(Value::String(v)) => !PLACEHOLDERS.contains(&v.trim()),
        _ => false,
    }
}
fn safe_iface_name(v: Option<&Value>) -> String {
    let t = strip(v);
    if t.is_empty() || t.chars().count() > 15 {
        return String::new();
    }
    if !t.chars().all(|c| c.is_ascii_alphanumeric() || "_.-".contains(c)) {
        return String::new();
    }
    if t.starts_with('.') || t.starts_with('-') {
        return String::new();
    }
    t
}
fn port_from_lines(lines: &[Value]) -> Option<i64> {
    for line in lines {
        let t = strip(Some(line));
        if t.is_empty() || t.starts_with('#') {
            continue;
        }
        let replaced = t.replace('=', " ");
        let parts: Vec<&str> = replaced.split_whitespace().collect();
        if parts.len() >= 2
            && parts[0].to_lowercase() == "port"
            && parts[1].chars().all(|c| c.is_ascii_digit())
            && !parts[1].is_empty()
        {
            return parts[1].parse::<i64>().ok();
        }
    }
    None
}
fn str_lines(text: &str) -> Vec<Value> {
    text.lines().map(|l| json!(l)).collect()
}

fn traffic_guard_constants(_inp: &Inp) -> Value {
    json!({"ok": true, "version": VERSION, "mode": MODE, "limit_gib": LIMIT_GIB,
        "rate_kbit": RATE_KBIT, "rate": format!("{}kbit", RATE_KBIT), "stages": STAGES,
        "sounds": SOUNDS, "bark_config_path": BARK_CONFIG_PATH, "state_path": STATE_PATH,
        "log_path": LOG_PATH, "circuit_path": CIRCUIT_PATH, "selfheal_path": SELFHEAL_PATH,
        "bark_server": BARK_SERVER, "health_escalate": HEALTH_ESCALATE,
        "dns_v4": DNS_V4, "dns_v6": DNS_V6, "chain": CHAIN, "calls": [], "logs": []})
}

fn read_bark_config(inp: &Inp) -> Value {
    if stage(inp) == "os" {
        return json!({"ok": true, "config": {}, "calls": [["read", BARK_CONFIG_PATH]],
            "logs": [format!("读取 Bark 配置失败：{}", err_text(inp, "error"))]});
    }
    let mut config = Map::new();
    for line in lst(inp.get("lines")) {
        let t = strip(Some(&line));
        if t.is_empty() || t.starts_with('#') || !t.contains('=') {
            continue;
        }
        let mut it = t.splitn(2, '=');
        let key = it.next().unwrap_or("").trim().to_string();
        let val = it.next().unwrap_or("").trim().trim_matches(|c| c == '"' || c == '\'').to_string();
        if !key.is_empty() {
            config.insert(key, json!(val));
        }
    }
    json!({"ok": true, "config": config, "calls": [["read", BARK_CONFIG_PATH]], "logs": []})
}

fn load_bark_settings(inp: &Inp) -> Value {
    let env = d(inp.get("env"));
    let file = d(inp.get("file"));
    let mut server = strip(env.get("server"));
    if server.is_empty() {
        server = strip(file.get("server"));
    }
    if server.is_empty() {
        server = BARK_SERVER.to_string();
    }
    let mut group = strip(env.get("group"));
    if group.is_empty() {
        group = strip(file.get("group"));
    }
    if group.is_empty() {
        group = "oracle-traffic-guard".to_string();
    }
    json!({"ok": true, "server": server.trim_end_matches('/'),
        "device_present": present(&env, "device") || present(&file, "device"),
        "enc_present": present(&env, "enc") || present(&file, "enc"),
        "group": group, "calls": [], "logs": []})
}

fn traffic_log(inp: &Inp) -> Value {
    let (ts, _, _) = now_parts(inp.get("now"));
    let line = format!("[{}] {}", ts, s(inp.get("msg")));
    let logs: Vec<Value> = if stage(inp) == "os" {
        vec![json!(format!("写入日志失败：{}", err_text(inp, "error")))]
    } else {
        Vec::new()
    };
    json!({"ok": true, "line": line,
        "calls": [["print", line], ["append", LOG_PATH, line]], "logs": logs})
}

fn run_command(inp: &Inp) -> Value {
    let argv: Vec<Value> = lst(inp.get("argv")).iter().map(|a| json!(s(Some(a)))).collect();
    if stage(inp) == "os" {
        return json!({"ok": true, "returncode": 127, "stdout": "",
            "stderr": err_text(inp, "error"), "calls": [["run", argv]], "logs": []});
    }
    let r = d(inp.get("result"));
    json!({"ok": true, "returncode": integer(r.get("returncode")).unwrap_or(0),
        "stdout": strip(r.get("stdout")), "stderr": strip(r.get("stderr")),
        "calls": [["run", argv]], "logs": []})
}

fn safe_iface(inp: &Inp) -> Value {
    let name = safe_iface_name(inp.get("iface"));
    json!({"ok": !name.is_empty(),
        "iface": if name.is_empty() { Value::Null } else { json!(name) },
        "calls": [], "logs": []})
}

fn detect_iface(inp: &Inp) -> Value {
    let route = s(inp.get("route"));
    let exists: Vec<String> = lst(inp.get("exists"))
        .iter()
        .map(|x| safe_iface_name(Some(x)))
        .filter(|x| !x.is_empty())
        .collect();
    let call = json!([["run", ["ip", "route", "show", "default"]]]);
    for line in route.lines() {
        let parts: Vec<&str> = line.split_whitespace().collect();
        if !parts.is_empty() && parts[0] == "default" {
            if let Some(idx) = parts.iter().position(|p| *p == "dev") {
                if idx + 1 < parts.len() {
                    let name = safe_iface_name(Some(&json!(parts[idx + 1])));
                    if !name.is_empty() {
                        return json!({"ok": true, "iface": name, "source": "route",
                            "calls": call, "logs": []});
                    }
                }
            }
        }
    }
    for cand in IFACE_CANDIDATES {
        if exists.iter().any(|x| x == cand) {
            return json!({"ok": true, "iface": cand, "source": "candidate",
                "calls": call, "logs": []});
        }
    }
    if let Some(first) = exists.first() {
        return json!({"ok": true, "iface": first, "source": "exists",
            "calls": call, "logs": []});
    }
    json!({"ok": true, "iface": "eth0", "source": "fallback", "calls": call, "logs": []})
}

fn sshd_files(inp: &Inp) -> (Vec<String>, Option<i64>) {
    let paths: Vec<String> = lst(inp.get("paths"))
        .iter()
        .map(|p| s(Some(p)))
        .filter(|p| !p.is_empty())
        .collect();
    let lines = d(inp.get("lines"));
    let mut drop: Vec<String> = paths.iter().filter(|p| p.contains("sshd_config.d")).cloned().collect();
    drop.sort();
    let main: Vec<String> = paths.iter().filter(|p| !p.contains("sshd_config.d")).cloned().collect();
    let ordered: Vec<String> = drop.into_iter().chain(main).collect();
    let mut port = None;
    for p in &ordered {
        port = port_from_lines(&lst(lines.get(p)));
        if port.is_some() {
            break;
        }
    }
    (ordered, port)
}

fn sshd_config_files(inp: &Inp) -> Value {
    let (files, port) = sshd_files(inp);
    json!({"ok": true, "files": files, "port": port, "calls": [], "logs": []})
}

fn detect_ssh_port(inp: &Inp) -> Value {
    for line in s(inp.get("ss")).lines() {
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.len() >= 3 && line.contains("sshd") {
            for tok in &parts {
                if tok.contains(':') {
                    let tail = tok.rsplit(':').next().unwrap_or("");
                    if !tail.is_empty() && tail.chars().all(|c| c.is_ascii_digit()) {
                        if let Ok(port) = tail.parse::<i64>() {
                            return json!({"ok": true, "port": port, "source": "ss",
                                "calls": [["run", ["ss", "-tlnp"]]], "logs": []});
                        }
                    }
                }
            }
        }
    }
    let calls = json!([["run", ["ss", "-tlnp"]], ["run", ["sshd", "-T"]]]);
    if let Some(port) = port_from_lines(&str_lines(&s(inp.get("sshd_t")))) {
        return json!({"ok": true, "port": port, "source": "sshd_t", "calls": calls, "logs": []});
    }
    let (_, port) = sshd_files(inp);
    if let Some(port) = port {
        return json!({"ok": true, "port": port, "source": "file", "calls": calls, "logs": []});
    }
    json!({"ok": true, "port": 22, "source": "default", "calls": calls, "logs": []})
}

fn curl_text(results: &Map<String, Value>, key: &str) -> String {
    match results.get(key) {
        Some(Value::Object(o)) => {
            if truthy(o.get("error")) {
                return String::new();
            }
            let t = strip(o.get("text"));
            if t.is_empty() { strip(o.get("stdout")) } else { t }
        }
        other => strip(other),
    }
}

fn ip_geo_info(inp: &Inp) -> Value {
    let results = d(inp.get("curl_results"));
    let mut calls: Vec<Value> = Vec::new();
    let mut ip = String::new();
    for (key, url) in [("ipify", "https://api.ipify.org"), ("ipsb", "https://api.ip.sb/ip"),
                       ("ipsb6", "https://api.ip.sb/ip")] {
        if key == "ipsb6" {
            calls.push(json!(["curl", url]));
        } else {
            calls.push(json!(["curl", "-4", url]));
        }
        let text = curl_text(&results, key);
        if valid_ip(&text) {
            ip = text;
            break;
        }
    }
    let mut geo = String::new();
    for (key, url) in [("geo_ipsb", "https://api.ip.sb/geoip"), ("geo_ipwho", "https://ipwho.is/")] {
        if key == "geo_ipsb" {
            calls.push(json!(["curl", "-4", url]));
        } else {
            calls.push(json!(["curl", url]));
        }
        let raw = results.get(key);
        let mut data: Option<Map<String, Value>> = match raw {
            Some(Value::Object(o)) if o.contains_key("city") || o.contains_key("country") => {
                Some(o.clone())
            }
            _ => None,
        };
        if data.is_none() {
            let text = curl_text(&results, key);
            if !text.is_empty() {
                if let Ok(Value::Object(o)) = serde_json::from_str::<Value>(&text) {
                    data = Some(o);
                }
            }
        }
        if let Some(data) = data {
            if data.get("success") == Some(&Value::Bool(false)) {
                continue;
            }
            let city = strip(data.get("city"));
            let country = strip(data.get("country"));
            geo = if !city.is_empty() && !country.is_empty() {
                format!("{}, {}", city, country)
            } else if !city.is_empty() {
                city
            } else {
                country
            };
            if !geo.is_empty() {
                break;
            }
        }
    }
    json!({"ok": true,
        "ip": if ip.is_empty() { Value::Null } else { json!(ip) },
        "geo": if geo.is_empty() { Value::Null } else { json!(geo) },
        "calls": calls, "logs": []})
}

fn bark_notify(inp: &Inp) -> Value {
    let settings = d(inp.get("settings"));
    let title = s(inp.get("title"));
    let body = s(inp.get("body"));
    let mut sound = strip(inp.get("sound"));
    if sound.is_empty() {
        sound = "alarm".to_string();
    }
    if !present(&settings, "device") || !present(&settings, "enc") {
        return json!({"ok": true, "sent": false, "reason": "missing_credentials",
            "calls": [], "logs": ["Bark 凭据缺失或为占位符，跳过通知"]});
    }
    let mut iv_hex = String::new();
    match inp.get("iv") {
        Some(Value::String(x)) => iv_hex = x.trim().to_string(),
        Some(Value::Array(a)) => {
            for x in a.iter().take(16) {
                iv_hex.push_str(&format!("{:02x}", integer(Some(x)).unwrap_or(0)));
            }
        }
        _ => {}
    }
    if iv_hex.len() != 32 || !iv_hex.chars().all(|c| c.is_ascii_hexdigit()) {
        iv_hex = "0".repeat(32);
    }
    let iv_hex = iv_hex.to_lowercase();
    let mut group = strip(settings.get("group"));
    if group.is_empty() {
        group = "oracle-traffic-guard".to_string();
    }
    let payload = json!({"title": title, "body": body, "sound": sound, "group": group});
    let mut server = strip(settings.get("server"));
    if server.is_empty() {
        server = BARK_SERVER.to_string();
    }
    let server = server.trim_end_matches('/').to_string();
    let calls = json!([
        ["openssl", "enc", "-aes-256-cbc", "-K", "<enc-key>", "-iv", iv_hex],
        ["curl", "-X", "POST", format!("{}/push", server), "--data-binary", "@-"]
    ]);
    if stage(inp) == "network" {
        return json!({"ok": true, "sent": false, "reason": "network", "payload": payload,
            "iv": iv_hex, "calls": calls,
            "logs": [format!("Bark 通知失败：{}", err_text(inp, "error"))]});
    }
    let openssl = d(inp.get("openssl"));
    let mut cipher = strip(openssl.get("ciphertext"));
    if cipher.is_empty() {
        cipher = "<aes256-cbc-base64>".to_string();
    }
    let curl = d(inp.get("curl"));
    let mut code = integer(curl.get("code"));
    if code.is_none() {
        let text = strip(curl.get("text"));
        if !text.is_empty() {
            if let Ok(Value::Object(o)) = serde_json::from_str::<Value>(&text) {
                code = integer(o.get("code"));
            }
        }
    }
    let sent = code == Some(200);
    let logs: Vec<Value> = if sent {
        Vec::new()
    } else {
        vec![json!(format!("Bark 通知失败：code={}",
            code.map(|c| c.to_string()).unwrap_or_else(|| "unknown".to_string())))]
    };
    json!({"ok": true, "sent": sent, "reason": if sent { "ok" } else { "api" },
        "payload": payload, "iv": iv_hex, "ciphertext": cipher, "code": code,
        "calls": calls, "logs": logs})
}

fn ip_tx_bytes(inp: &Inp) -> Value {
    let mut text = s(inp.get("result"));
    if text.is_empty() {
        text = strip(d(inp.get("result")).get("stdout"));
    }
    let lines: Vec<&str> = text.lines().collect();
    let mut value: i64 = 0;
    for i in 0..lines.len() {
        if lines[i].contains("TX:") && i + 1 < lines.len() {
            let parts: Vec<&str> = lines[i + 1].split_whitespace().collect();
            if !parts.is_empty() && parts[0].chars().all(|c| c.is_ascii_digit()) {
                value = parts[0].parse::<i64>().unwrap_or(0);
            }
            break;
        }
    }
    let mut iface = safe_iface_name(inp.get("iface"));
    if iface.is_empty() {
        iface = "eth0".to_string();
    }
    json!({"ok": true, "tx_bytes": value,
        "calls": [["run", ["ip", "-s", "link", "show", iface]]], "logs": []})
}

fn vnstat_month_row(inp: &Inp) -> Value {
    let raw = inp.get("result");
    let mut data: Option<Map<String, Value>> = match raw {
        Some(Value::Object(o)) => Some(o.clone()),
        _ => None,
    };
    if data.is_none() {
        let text = strip(raw);
        if !text.is_empty() {
            if let Ok(Value::Object(o)) = serde_json::from_str::<Value>(&text) {
                data = Some(o);
            }
        }
    }
    let (_, year, month) = now_parts(inp.get("now"));
    let mut iface = safe_iface_name(inp.get("iface"));
    if iface.is_empty() {
        iface = "eth0".to_string();
    }
    let mut row = json!({"found": false, "rx": 0, "tx": 0,
        "year": year, "month": month, "iface": iface});
    if let Some(data) = data {
        for item in lst(data.get("interfaces")) {
            let item = d(Some(&item));
            if strip(item.get("name")) != iface {
                continue;
            }
            for entry in lst(d(item.get("traffic")).get("month")) {
                let entry = d(Some(&entry));
                let date = d(entry.get("date"));
                if integer(date.get("year")) == Some(year)
                    && integer(date.get("month")) == Some(month)
                {
                    row = json!({"found": true,
                        "rx": integer(entry.get("rx")).unwrap_or(0),
                        "tx": integer(entry.get("tx")).unwrap_or(0),
                        "year": year, "month": month, "iface": iface});
                    break;
                }
            }
            break;
        }
    }
    json!({"ok": true, "row": row,
        "calls": [["run", ["vnstat", "--json", "-i", iface]]], "logs": []})
}

fn monthly_tx_gib(inp: &Inp) -> Value {
    let row = d(inp.get("row"));
    let tx = integer(row.get("tx")).unwrap_or(0);
    let found = truthy(row.get("found"));
    let healthy = found && tx > 0;
    let gib = if healthy {
        json!(round_n(tx as f64 / 1073741824.0, 3))
    } else {
        json!(0)
    };
    let logs: Vec<Value> = if healthy {
        Vec::new()
    } else {
        vec![json!(format!("vnstat 数据不健康：found={} tx={}",
            if found { "True" } else { "False" }, tx))]
    };
    json!({"ok": true, "tx_gib": gib, "healthy": healthy, "calls": [], "logs": logs})
}

fn rx_tx_gib(inp: &Inp) -> Value {
    let row = d(inp.get("row"));
    let rx = integer(row.get("rx")).unwrap_or(0);
    let tx = integer(row.get("tx")).unwrap_or(0);
    json!({"ok": true, "rx_gib": round_n(rx as f64 / 1073741824.0, 3),
        "tx_gib": round_n(tx as f64 / 1073741824.0, 3), "calls": [], "logs": []})
}

fn backend(inp: &Inp) -> (Option<String>, Option<String>, Vec<Value>) {
    let which = d(inp.get("which"));
    let v4 = strip(which.get("iptables"));
    let v6 = strip(which.get("ip6tables"));
    let mut logs: Vec<Value> = Vec::new();
    if v4.is_empty() {
        logs.push(json!("未找到 iptables，流量熔断不可用"));
    }
    if v6.is_empty() {
        logs.push(json!("未找到 ip6tables，IPv6 熔断不可用"));
    }
    (
        if v4.is_empty() { None } else { Some(v4) },
        if v6.is_empty() { None } else { Some(v6) },
        logs,
    )
}

fn iptables_backend(inp: &Inp) -> Value {
    let (v4, v6, logs) = backend(inp);
    json!({"ok": v4.is_some(), "iptables": v4, "ip6tables": v6, "calls": [], "logs": logs})
}

fn ensure(inp: &Inp, tool: &str) -> Value {
    let results: Vec<i64> = lst(inp.get("results"))
        .iter()
        .map(|x| integer(Some(x)).unwrap_or(0))
        .collect();
    let mut calls: Vec<Value> = vec![
        json!([tool, "-N", CHAIN]),
        json!([tool, "-C", "OUTPUT", "-j", CHAIN]),
    ];
    let check_rc = if results.len() > 1 { results[1] } else { 1 };
    if check_rc == 0 {
        return json!({"ok": true, "ensured": true, "calls": calls, "logs": []});
    }
    calls.push(json!([tool, "-I", "OUTPUT", "1", "-j", CHAIN]));
    let insert_rc = if results.len() > 2 { results[2] } else { 0 };
    let ensured = insert_rc == 0;
    let logs: Vec<Value> = if ensured {
        Vec::new()
    } else {
        vec![json!(format!("插入 {} OUTPUT 跳转失败 rc={}", tool, insert_rc))]
    };
    json!({"ok": ensured, "ensured": ensured, "calls": calls, "logs": logs})
}

fn ensure_circuit_chain(inp: &Inp) -> Value {
    ensure(inp, "iptables")
}
fn ensure_circuit_chain6(inp: &Inp) -> Value {
    ensure(inp, "ip6tables")
}

fn chain_last(inp: &Inp) -> (String, bool) {
    let lines: Vec<String> = s(inp.get("rule"))
        .lines()
        .map(|l| l.trim().to_string())
        .filter(|l| !l.is_empty())
        .collect();
    let last = lines.last().cloned().unwrap_or_default();
    let is_drop = last.ends_with("-j DROP");
    (last, is_drop)
}

fn circuit_chain_last(inp: &Inp) -> Value {
    let (last, is_drop) = chain_last(inp);
    json!({"ok": true,
        "last": if last.is_empty() { Value::Null } else { json!(last) },
        "is_drop": is_drop, "calls": [], "logs": []})
}

fn circuit_chain_broken(inp: &Inp) -> Value {
    let state = d(inp.get("state"));
    let (last, is_drop) = chain_last(inp);
    let tripped = truthy(state.get("tripped"));
    let broken = tripped != is_drop;
    let logs: Vec<Value> = if broken {
        vec![json!(format!(
            "熔断状态与规则不一致：state_tripped={} rule_drop={}，以规则为准",
            if tripped { "True" } else { "False" },
            if is_drop { "True" } else { "False" }
        ))]
    } else {
        Vec::new()
    };
    json!({"ok": true, "broken": broken, "tripped": is_drop, "state_tripped": tripped,
        "last": if last.is_empty() { Value::Null } else { json!(last) },
        "calls": [], "logs": logs})
}

fn save_iptables_rules(inp: &Inp) -> Value {
    let which = d(inp.get("which"));
    let mut tool = strip(inp.get("tool"));
    if tool.is_empty() {
        tool = "iptables".to_string();
    }
    if strip(which.get(&tool)).is_empty() {
        return json!({"ok": false, "saved": false, "calls": [],
            "logs": [format!("未找到 {}-save，跳过保存规则", tool)]});
    }
    let r = d(inp.get("result"));
    let rc = integer(r.get("returncode")).unwrap_or(0);
    let saved = rc == 0;
    let logs: Vec<Value> = if saved {
        Vec::new()
    } else {
        vec![json!(format!("保存 {} 规则失败 rc={} {}", tool, rc, strip(r.get("stderr"))))]
    };
    json!({"ok": saved, "saved": saved,
        "calls": [["run", [format!("{}-save", tool)]]], "logs": logs})
}

fn bark_ips_list(inp: &Inp) -> Vec<String> {
    let mut ips: Vec<String> = Vec::new();
    for item in lst(inp.get("infos")) {
        let mut ip = strip(Some(&item));
        if ip.is_empty() {
            ip = strip(d(Some(&item)).get("address"));
        }
        if valid_ip(&ip) && !ips.contains(&ip) {
            ips.push(ip);
        }
    }
    ips
}

fn bark_server_ips(inp: &Inp) -> Value {
    if stage(inp) == "network" {
        return json!({"ok": true, "ips": [], "calls": [["getaddrinfo", "api.day.app"]],
            "logs": [format!("解析 Bark 服务器 IP 失败：{}", err_text(inp, "error"))]});
    }
    json!({"ok": true, "ips": bark_ips_list(inp),
        "calls": [["getaddrinfo", "api.day.app"]], "logs": []})
}

fn rule(parts: &[&str]) -> Value {
    let mut v: Vec<Value> = vec![json!("-A"), json!(CHAIN)];
    for p in parts {
        v.push(json!(p));
    }
    Value::Array(v)
}

fn trip_rules(ssh_port: i64, bark_ips: &[String]) -> (Vec<Value>, Vec<Value>) {
    let port = ssh_port.to_string();
    let mut v4: Vec<Value> = vec![
        rule(&["-o", "lo", "-j", "RETURN"]),
        rule(&["-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "RETURN"]),
        rule(&["-p", "tcp", "--sport", &port, "-j", "RETURN"]),
        rule(&["-d", "10.0.0.0/8", "-j", "RETURN"]),
        rule(&["-d", "172.16.0.0/12", "-j", "RETURN"]),
        rule(&["-d", "192.168.0.0/16", "-j", "RETURN"]),
    ];
    for dns in DNS_V4 {
        v4.push(rule(&["-d", dns, "-p", "udp", "--dport", "53", "-j", "RETURN"]));
        v4.push(rule(&["-d", dns, "-p", "tcp", "--dport", "53", "-j", "RETURN"]));
    }
    for ip in bark_ips {
        if valid_ipv4(ip) {
            v4.push(rule(&["-d", ip, "-p", "tcp", "--dport", "443", "-j", "RETURN"]));
        }
    }
    v4.push(rule(&["-j", "DROP"]));
    let mut v6: Vec<Value> = vec![
        rule(&["-o", "lo", "-j", "RETURN"]),
        rule(&["-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "RETURN"]),
        rule(&["-p", "tcp", "--sport", &port, "-j", "RETURN"]),
        rule(&["-d", "fc00::/7", "-j", "RETURN"]),
        rule(&["-d", "fe80::/10", "-j", "RETURN"]),
    ];
    for dns in DNS_V6 {
        v6.push(rule(&["-d", dns, "-p", "udp", "--dport", "53", "-j", "RETURN"]));
        v6.push(rule(&["-d", dns, "-p", "tcp", "--dport", "53", "-j", "RETURN"]));
    }
    for ip in bark_ips {
        if valid_ipv6(ip) {
            v6.push(rule(&["-d", ip, "-p", "tcp", "--dport", "443", "-j", "RETURN"]));
        }
    }
    v6.push(rule(&["-j", "DROP"]));
    (v4, v6)
}

fn trip_circuit(inp: &Inp) -> Value {
    let mut state = d(inp.get("state"));
    let results = d(inp.get("results"));
    let which_val = results.get("which").cloned().or_else(|| inp.get("which").cloned());
    let mut backend_inp = Map::new();
    backend_inp.insert("which".to_string(), which_val.unwrap_or(Value::Null));
    let (v4_tool, v6_tool, mut logs) = backend(&backend_inp);
    let mut calls: Vec<Value> = Vec::new();
    let mut e4_inp = Map::new();
    e4_inp.insert("results".to_string(),
                  results.get("ensure_v4").cloned().unwrap_or(Value::Null));
    let ensure4 = ensure(&e4_inp, "iptables");
    calls.extend(lst(ensure4.get("calls")));
    if v4_tool.is_none() || ensure4.get("ensured") != Some(&Value::Bool(true)) {
        logs.extend(lst(ensure4.get("logs")));
        return json!({"ok": false, "tripped": false, "state": state,
            "calls": calls, "logs": logs});
    }
    let mut e6_inp = Map::new();
    e6_inp.insert("results".to_string(),
                  results.get("ensure_v6").cloned().unwrap_or(Value::Null));
    let ensure6 = ensure(&e6_inp, "ip6tables");
    calls.extend(lst(ensure6.get("calls")));
    let v6_ok = v6_tool.is_some() && ensure6.get("ensured") == Some(&Value::Bool(true));
    if !v6_ok {
        logs.push(json!("IPv6 熔断不可用，仅熔断 IPv4"));
        logs.extend(lst(ensure6.get("logs")));
    }
    let ssh_port = integer(inp.get("ssh_port")).unwrap_or(22);
    let mut ips_inp = Map::new();
    ips_inp.insert("infos".to_string(),
                   inp.get("bark_ips").cloned().unwrap_or(Value::Null));
    let bark_ips = bark_ips_list(&ips_inp);
    let rx = num(inp.get("rx_gib")).unwrap_or(0.0);
    let tx = num(inp.get("tx_gib")).unwrap_or(0.0);
    let mut reason = strip(inp.get("reason"));
    if reason.is_empty() {
        reason = "流量超限".to_string();
    }
    let mut ip = strip(inp.get("ip"));
    if ip.is_empty() {
        ip = "未知".to_string();
    }
    let mut geo = strip(inp.get("geo"));
    if geo.is_empty() {
        geo = "未知".to_string();
    }
    let body = format!(
        "{}\nIP：{}\n位置：{}\n本月流量 RX {:.3} GiB / TX {:.3} GiB，SSH 端口 {} 仍可连入",
        reason, ip, geo, rx, tx, ssh_port
    );
    calls.push(json!(["bark_notify", "⚠️ 流量熔断", body, "alarm"]));
    let (v4_rules, v6_rules) = trip_rules(ssh_port, &bark_ips);
    for r in &v4_rules {
        let mut c: Vec<Value> = vec![json!("iptables")];
        c.extend(lst(Some(r)));
        calls.push(Value::Array(c));
    }
    if v6_ok {
        for r in &v6_rules {
            let mut c: Vec<Value> = vec![json!("ip6tables")];
            c.extend(lst(Some(r)));
            calls.push(Value::Array(c));
        }
    }
    let (ts, year, month) = now_parts(inp.get("now"));
    state.insert("tripped".to_string(), json!(true));
    state.insert("reason".to_string(), json!(reason));
    state.insert("tripped_at".to_string(), json!(ts));
    state.insert("month".to_string(), json!(format!("{:04}-{:02}", year, month)));
    calls.push(json!(["write_json", CIRCUIT_PATH, state.clone()]));
    calls.push(json!(["save_rules", "iptables"]));
    if v6_ok {
        calls.push(json!(["save_rules", "ip6tables"]));
    }
    logs.push(json!(format!("流量熔断已触发：{}", reason)));
    json!({"ok": true, "tripped": true, "v6_tripped": v6_ok, "state": state,
        "rules_v4": v4_rules,
        "rules_v6": if v6_ok { json!(v6_rules) } else { json!([]) },
        "bark_body": body, "calls": calls, "logs": logs})
}

fn reset_circuit(inp: &Inp) -> Value {
    let calls = json!([
        ["iptables", "-F", CHAIN], ["ip6tables", "-F", CHAIN],
        ["iptables", "-A", CHAIN, "-j", "RETURN"],
        ["ip6tables", "-A", CHAIN, "-j", "RETURN"],
        ["unlink", CIRCUIT_PATH], ["save_rules", "iptables"],
        ["save_rules", "ip6tables"]
    ]);
    let mut logs: Vec<Value> = vec![json!("流量熔断已解除")];
    if stage(inp) == "os" {
        logs.push(json!(format!("删除熔断状态文件失败：{}", err_text(inp, "error"))));
    }
    json!({"ok": true, "reset": true,
        "state": {"tripped": false, "limited": false}, "calls": calls, "logs": logs})
}

fn rate_limited(inp: &Inp) -> Value {
    let mut text = s(inp.get("result"));
    if text.is_empty() {
        text = strip(d(inp.get("result")).get("stdout"));
    }
    let mut iface = safe_iface_name(inp.get("iface"));
    if iface.is_empty() {
        iface = "eth0".to_string();
    }
    json!({"ok": true, "limited": text.contains("tbf"),
        "calls": [["run", ["tc", "qdisc", "show", "dev", iface]]], "logs": []})
}

fn safe_rate_str(v: Option<&Value>) -> (String, bool) {
    let t = strip(v).to_lowercase().replace(' ', "");
    let mut ok = false;
    for unit in ["kbit", "mbit", "gbit"] {
        if let Some(prefix) = t.strip_suffix(unit) {
            if !prefix.is_empty()
                && prefix.chars().all(|c| c.is_ascii_digit())
                && prefix.parse::<i64>().map(|n| n > 0).unwrap_or(false)
            {
                ok = true;
            }
        }
    }
    (if ok { t } else { format!("{}kbit", RATE_KBIT) }, ok)
}

fn safe_rate_value(inp: &Inp) -> Value {
    let (rate, valid) = safe_rate_str(inp.get("value"));
    json!({"ok": true, "rate": rate, "valid": valid, "calls": [], "logs": []})
}

fn apply_rate_limit(inp: &Inp) -> Value {
    let mut iface = safe_iface_name(inp.get("iface"));
    if iface.is_empty() {
        iface = "eth0".to_string();
    }
    let (rate, _) = safe_rate_str(inp.get("rate"));
    let results: Vec<i64> = lst(inp.get("results"))
        .iter()
        .map(|x| integer(Some(x)).unwrap_or(0))
        .collect();
    let add_rc = if results.len() > 1 {
        results[1]
    } else if !results.is_empty() {
        results[0]
    } else {
        0
    };
    let mut calls: Vec<Value> = vec![
        json!(["tc", "qdisc", "del", "dev", iface, "root"]),
        json!(["tc", "qdisc", "add", "dev", iface, "root", "tbf", "rate", rate,
               "burst", "32kb", "latency", "400ms"]),
    ];
    let geo = d(inp.get("ip_geo"));
    let rx_tx_v = d(inp.get("rx_tx"));
    if add_rc != 0 {
        calls.push(json!(["bark_notify", "⚠️ 流量限速失败",
                          format!("tc 限速失败 rc={}", add_rc), "alarm"]));
        return json!({"ok": false, "limited": false, "rate": rate, "calls": calls,
            "logs": [format!("应用流量限速失败 rc={}", add_rc)]});
    }
    let mut ip = strip(geo.get("ip"));
    if ip.is_empty() {
        ip = "未知".to_string();
    }
    let mut place = strip(geo.get("geo"));
    if place.is_empty() {
        place = "未知".to_string();
    }
    let body = format!(
        "已限速至 {}\nIP：{}\n位置：{}\n本月流量 RX {:.3} GiB / TX {:.3} GiB",
        rate, ip, place,
        num(rx_tx_v.get("rx_gib")).unwrap_or(0.0),
        num(rx_tx_v.get("tx_gib")).unwrap_or(0.0)
    );
    calls.push(json!(["bark_notify", "⚠️ 流量限速", body, "alarm"]));
    json!({"ok": true, "limited": true, "rate": rate, "bark_body": body,
        "calls": calls, "logs": [format!("流量已限速至 {}", rate)]})
}

fn reset_rate_limit(inp: &Inp) -> Value {
    let mut iface = safe_iface_name(inp.get("iface"));
    if iface.is_empty() {
        iface = "eth0".to_string();
    }
    json!({"ok": true, "limited": false,
        "calls": [["tc", "qdisc", "del", "dev", iface, "root"]],
        "logs": ["流量限速已解除"]})
}

fn run_selfheal(inp: &Inp) -> Value {
    if !truthy(inp.get("exists")) {
        return json!({"ok": true, "ran": false, "calls": [],
            "logs": [format!("自愈脚本不存在，跳过：{}", SELFHEAL_PATH)]});
    }
    let r = d(inp.get("result"));
    let rc = integer(r.get("returncode")).unwrap_or(0);
    let mut logs: Vec<Value> = Vec::new();
    if stage(inp) == "os" || rc != 0 {
        let fallback = strip(r.get("stderr"));
        logs.push(json!(format!("自愈脚本执行失败 rc={} {}",
            rc, err_text(inp, &fallback))));
    }
    json!({"ok": rc == 0 && stage(inp) != "os", "ran": true, "returncode": rc,
        "calls": [["run", ["bash", SELFHEAL_PATH], "timeout", 120]], "logs": logs})
}

fn traffic_check(inp: &Inp) -> Value {
    let mut state = d(inp.get("state"));
    let (ts, year, month) = now_parts(inp.get("now"));
    let month_key = format!("{:04}-{:02}", year, month);
    let mut calls: Vec<Value> = vec![
        json!(["run_selfheal"]),
        json!(["ensure_chain"]),
        json!(["ensure_chain6"]),
    ];
    let mut logs: Vec<Value> = Vec::new();
    if strip(state.get("month")) != month_key {
        state = Map::new();
        state.insert("month".to_string(), json!(month_key));
        state.insert("notified_stages".to_string(), json!([]));
        state.insert("health_streak".to_string(), json!(0));
        state.insert("tripped".to_string(), json!(false));
        state.insert("limited".to_string(), json!(false));
        logs.push(json!(format!("新月份，重置流量状态：{}", month_key)));
    }
    let mut notified: Vec<i64> = lst(state.get("notified_stages"))
        .iter()
        .filter_map(|x| integer(Some(x)))
        .collect();
    let mut streak = integer(state.get("health_streak")).unwrap_or(0);
    let tx = num(inp.get("tx_gib")).unwrap_or(0.0);
    let rx = num(inp.get("rx_gib")).unwrap_or(0.0);
    let limit = num(inp.get("limit_gib")).unwrap_or(LIMIT_GIB as f64);
    let limit = if limit == 0.0 { LIMIT_GIB as f64 } else { limit };
    let mode = integer(inp.get("mode")).unwrap_or(MODE);
    let healthy = truthy(inp.get("health"));
    let mut actions: Vec<Value> = Vec::new();
    if !healthy {
        streak += 1;
        logs.push(json!(format!("流量数据不健康，连续 {} 次", streak)));
        if streak == 1 || streak >= HEALTH_ESCALATE {
            calls.push(json!(["bark_notify", "⚠️ 流量监控异常",
                              format!("vnstat 数据不健康，连续 {} 次", streak), "alarm"]));
            actions.push(json!("health_bark"));
        }
    } else {
        streak = 0;
        let pct = round_n(if limit > 0.0 { tx / limit * 100.0 } else { 0.0 }, 1);
        if tx >= limit
            && !truthy(state.get("tripped"))
            && !truthy(state.get("limited"))
        {
            let geo = d(inp.get("ip_geo"));
            if mode == 0 {
                calls.push(json!(["trip_circuit",
                    format!("本月流量 {:.3} GiB 已达上限 {:.3} GiB", tx, limit)]));
                state.insert("tripped".to_string(), json!(true));
                actions.push(json!("trip"));
            } else if mode == 1 {
                calls.push(json!(["apply_rate_limit", format!("{}kbit", RATE_KBIT)]));
                state.insert("limited".to_string(), json!(true));
                actions.push(json!("rate_limit"));
            } else {
                let mut ip = strip(geo.get("ip"));
                if ip.is_empty() {
                    ip = "未知".to_string();
                }
                let mut place = strip(geo.get("geo"));
                if place.is_empty() {
                    place = "未知".to_string();
                }
                calls.push(json!(["bark_notify", "⚠️ 流量超限",
                    format!("本月流量 {:.3} GiB 已达上限 {:.3} GiB（IP {}，{}）",
                            tx, limit, ip, place), "alarm"]));
                actions.push(json!("notify_only"));
            }
        } else {
            for st in STAGES {
                if pct >= st as f64 && !notified.contains(&st) {
                    notified.push(st);
                    calls.push(json!(["bark_notify", "流量提醒",
                        format!("本月流量已达上限的 {}%（{:.3} / {:.3} GiB）",
                                st, tx, limit), "bell"]));
                    actions.push(json!(format!("stage_{}", st)));
                    break;
                }
            }
        }
    }
    if truthy(inp.get("broken")) {
        logs.push(json!("检测到熔断链状态不一致，以规则为准"));
        state.insert("tripped".to_string(), json!(truthy(inp.get("chain_tripped"))));
    }
    notified.sort_by(|a, b| b.cmp(a));
    state.insert("notified_stages".to_string(), json!(notified));
    state.insert("health_streak".to_string(), json!(streak));
    state.insert("tx_gib".to_string(), json!(round_n(tx, 3)));
    state.insert("rx_gib".to_string(), json!(round_n(rx, 3)));
    state.insert("healthy".to_string(), json!(healthy));
    state.insert("checked_at".to_string(), json!(ts));
    calls.push(json!(["write_json", STATE_PATH, state.clone()]));
    json!({"ok": true, "state": state, "actions": actions,
        "percent": round_n(if limit > 0.0 { tx / limit * 100.0 } else { 0.0 }, 1),
        "calls": calls, "logs": logs})
}

fn traffic_status(inp: &Inp) -> Value {
    let state = d(inp.get("state"));
    let tx = num(state.get("tx_gib")).unwrap_or(0.0);
    let rx = num(state.get("rx_gib")).unwrap_or(0.0);
    let limit = num(inp.get("limit_gib")).unwrap_or(LIMIT_GIB as f64);
    let limit = if limit == 0.0 { LIMIT_GIB as f64 } else { limit };
    let pct = round_n(if limit > 0.0 { tx / limit * 100.0 } else { 0.0 }, 1);
    let mut month = strip(state.get("month"));
    if month.is_empty() {
        month = "未知".to_string();
    }
    let stages: Vec<String> = lst(state.get("notified_stages"))
        .iter()
        .map(|x| match x {
            Value::String(v) => v.clone(),
            other => other.to_string(),
        })
        .collect();
    let lines: Vec<String> = vec![
        format!("月份：{}", month),
        format!("本月流量：RX {:.3} GiB / TX {:.3} GiB", rx, tx),
        format!("上限：{:.3} GiB（已用 {:.1}%）", limit, pct),
        format!("熔断：{}", if truthy(state.get("tripped")) { "已触发" } else { "未触发" }),
        format!("限速：{}", if truthy(state.get("limited")) { "已限速" } else { "未限速" }),
        format!("健康：{}", if truthy(state.get("healthy")) { "正常" } else { "异常" }),
        format!("已通知阶段：{}",
                if stages.is_empty() { "无".to_string() } else { stages.join(", ") }),
    ];
    json!({"ok": true, "lines": lines, "text": lines.join("\n"),
        "calls": [], "logs": []})
}

fn traffic_main(inp: &Inp) -> Value {
    let args: Vec<String> = lst(inp.get("args"))
        .iter()
        .map(|a| strip(Some(a)))
        .collect();
    let cmd = match args.first().map(|x| x.as_str()) {
        Some(c @ ("status" | "test" | "trip" | "reset" | "check")) => c,
        _ => "check",
    };
    let calls = match cmd {
        "status" => json!([["traffic_status"]]),
        "test" => json!([["bark_notify", "流量守护测试", "测试通知", "bell"]]),
        "trip" => json!([["trip_circuit", "手动触发"]]),
        "reset" => json!([["reset_circuit"], ["reset_rate_limit"]]),
        _ => json!([["traffic_check"]]),
    };
    json!({"ok": true, "command": cmd, "calls": calls, "logs": []})
}

fn dispatch(op: &str, inp: &Inp) -> Option<Value> {
    Some(match op {
        "traffic_guard_constants" => traffic_guard_constants(inp),
        "read_bark_config" => read_bark_config(inp),
        "load_bark_settings" => load_bark_settings(inp),
        "traffic_log" => traffic_log(inp),
        "run_command" => run_command(inp),
        "safe_iface" => safe_iface(inp),
        "detect_iface" => detect_iface(inp),
        "sshd_config_files" => sshd_config_files(inp),
        "detect_ssh_port" => detect_ssh_port(inp),
        "ip_geo_info" => ip_geo_info(inp),
        "bark_notify" => bark_notify(inp),
        "ip_tx_bytes" => ip_tx_bytes(inp),
        "vnstat_month_row" => vnstat_month_row(inp),
        "monthly_tx_gib" => monthly_tx_gib(inp),
        "rx_tx_gib" => rx_tx_gib(inp),
        "iptables_backend" => iptables_backend(inp),
        "ensure_circuit_chain" => ensure_circuit_chain(inp),
        "ensure_circuit_chain6" => ensure_circuit_chain6(inp),
        "circuit_chain_last" => circuit_chain_last(inp),
        "circuit_chain_broken" => circuit_chain_broken(inp),
        "save_iptables_rules" => save_iptables_rules(inp),
        "bark_server_ips" => bark_server_ips(inp),
        "trip_circuit" => trip_circuit(inp),
        "reset_circuit" => reset_circuit(inp),
        "rate_limited" => rate_limited(inp),
        "safe_rate_value" => safe_rate_value(inp),
        "apply_rate_limit" => apply_rate_limit(inp),
        "reset_rate_limit" => reset_rate_limit(inp),
        "run_selfheal" => run_selfheal(inp),
        "traffic_check" => traffic_check(inp),
        "traffic_status" => traffic_status(inp),
        "traffic_main" => traffic_main(inp),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = std::io::stdin().take(1024 * 1024 + 1).read_to_string(&mut buf);
    if buf.len() > 1024 * 1024 {
        println!("{}", json!({"ok": false,
            "error": {"code": "bad_input", "message": "input exceeds 1MiB"}}));
        std::process::exit(1);
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => {
            println!("{}", json!({"ok": false,
                "error": {"code": "bad_json", "message": "invalid json"}}));
            std::process::exit(1);
        }
    };
    let obj = match req.as_object() {
        Some(o) => o.clone(),
        None => {
            println!("{}", json!({"ok": false,
                "error": {"code": "bad_input", "message": "request must be object"}}));
            std::process::exit(1);
        }
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        println!("{}", json!({"ok": false,
            "error": {"code": "bad_schema_version", "message": "schema_version must be 1"}}));
        std::process::exit(1);
    }
    let op = s(obj.get("op"));
    let inp = d(obj.get("input"));
    match dispatch(&op, &inp) {
        Some(result) => {
            println!("{}", json!({"ok": true, "schema_version": 1, "result": result}));
        }
        None => {
            println!("{}", json!({"ok": false,
                "error": {"code": "unknown_op", "message": "unknown op"}}));
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn inp(v: Value) -> Inp {
        v.as_object().cloned().unwrap_or_default()
    }

    #[test]
    fn constants_and_iface() {
        let r = dispatch("traffic_guard_constants", &inp(json!({}))).unwrap();
        assert_eq!(r["limit_gib"], json!(200));
        assert_eq!(r["stages"], json!([100, 50, 20, 5]));
        let r = dispatch("safe_iface", &inp(json!({"iface": "bad iface"}))).unwrap();
        assert_eq!(r["ok"], json!(false));
    }

    #[test]
    fn ssh_port_priority() {
        let r = dispatch("detect_ssh_port", &inp(json!({
            "ss": "LISTEN 0 128 0.0.0.0:16789 0.0.0.0:* users:((\"sshd\",pid=1))",
            "sshd_t": "port 22"}))).unwrap();
        assert_eq!(r["port"], json!(16789));
        let r = dispatch("detect_ssh_port", &inp(json!({}))).unwrap();
        assert_eq!(r["port"], json!(22));
    }

    #[test]
    fn trip_rules_drop_last() {
        let r = dispatch("trip_circuit", &inp(json!({
            "reason": "x", "ssh_port": 16789, "bark_ips": ["203.0.113.10"],
            "results": {"which": {"iptables": "/usr/sbin/iptables",
                                  "ip6tables": "/usr/sbin/ip6tables"},
                        "ensure_v4": [0, 0], "ensure_v6": [0, 0]}}))).unwrap();
        assert_eq!(r["tripped"], json!(true));
        let rules = r["rules_v4"].as_array().unwrap();
        assert_eq!(rules.last().unwrap(), &json!(["-A", CHAIN, "-j", "DROP"]));
    }

    #[test]
    fn check_stages_and_health() {
        let r = dispatch("traffic_check", &inp(json!({
            "state": {"month": "2026-12", "notified_stages": []},
            "now": "2026-12-25T00:00:00Z", "health": true,
            "tx_gib": 120.0, "limit_gib": 200}))).unwrap();
        assert_eq!(r["actions"], json!(["stage_50"]));
        let r = dispatch("traffic_check", &inp(json!({
            "state": {"month": "2026-12", "health_streak": 5},
            "now": "2026-12-25T00:00:00Z", "health": false}))).unwrap();
        assert_eq!(r["actions"], json!(["health_bark"]));
    }
}
