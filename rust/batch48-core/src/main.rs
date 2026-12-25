use serde_json::{json, Map, Value};
use std::io::Read;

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
fn get<'a>(i: &'a Value, k: &str) -> &'a Value {
    i.get(k).unwrap_or(&Value::Null)
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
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
                    format!("{:.1}", f)
                } else {
                    let s = format!("{}", f);
                    s
                }
            }
        }
        other => other.to_string(),
    }
}
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        _ => None,
    }
}
fn num_or0(v: &Value) -> f64 {
    num(v).unwrap_or(0.0)
}
fn num_value(f: f64) -> Value {
    if f == f.trunc() && f.abs() < 9e15 {
        json!(f as i64)
    } else {
        json!(f)
    }
}
fn int_approx(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => n.as_i64().or_else(|| n.as_f64().map(|f| f as i64)),
        Value::String(s) => s.trim().replace('_', "").parse::<i64>().ok(),
        _ => None,
    }
}

const ART: &str = "__  __           ____     ___    _____\n|  \\/  |         | __ )   / _ \\  |_   _|\n| |\\/| |         |  _ \\  | | | |   | |\n| |  | |         | |_) | | |_| |   | |\n|_|  |_|  _____  |____/   \\___/    |_|";

fn build_banner(sysinfo: &Value) -> Value {
    let mut lines: Vec<String> = vec![
        String::new(),
        format!("\x1b[1;36m{}\x1b[0m", ART.trim_matches('\n')),
        "\x1b[1;35mM_Bot · Web SSH\x1b[0m".into(),
        String::new(),
    ];
    let info: Vec<String> = match sysinfo.as_str() {
        Some(s) => s
            .lines()
            .map(|l| l.trim().to_string())
            .filter(|l| !l.is_empty())
            .collect(),
        None => vec![],
    };
    if info.is_empty() {
        lines.push("(系统信息获取失败)".into());
    } else {
        for (i, ln) in info.iter().enumerate() {
            match i {
                0 => lines.push(format!("\x1b[33m{}\x1b[0m", ln)),
                1 => lines.push(format!("\x1b[32m{}\x1b[0m", ln)),
                _ => lines.push(ln.clone()),
            }
        }
    }
    lines.push(String::new());
    json!(lines.join("\n") + "\n")
}

fn tickets_obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn ticket_create(i: &Value) -> Value {
    let mut out = tickets_obj(get(i, "tickets"));
    let now = num_or0(get(i, "now"));
    out.retain(|_, rec| {
        !(rec.is_object()
            && num(rec.get("expires").unwrap_or(&Value::Null))
                .map(|e| e <= now)
                .unwrap_or(false))
    });
    out.insert(
        py_str(get(i, "ticket")),
        json!({"username": get(i,"username"), "expires": num_value(now + 60.0)}),
    );
    json!([Value::Object(out), get(i, "ticket")])
}
fn ticket_consume_map(
    mut out: Map<String, Value>,
    ticket: &Value,
    now: f64,
) -> (Value, Map<String, Value>) {
    if !truthy(ticket) {
        return (Value::Null, out);
    }
    let rec = out.remove(&py_str(ticket));
    match rec {
        Some(r) if r.is_object() => {
            let exp = num(r.get("expires").unwrap_or(&Value::Null));
            if exp.map(|e| e <= now).unwrap_or(true) {
                (Value::Null, out)
            } else {
                (r.get("username").cloned().unwrap_or(Value::Null), out)
            }
        }
        _ => (Value::Null, out),
    }
}

fn normalize_fp(fp: &Value) -> String {
    if fp.is_null() {
        return String::new();
    }
    let mut s = py_str(fp).trim().to_string();
    if s.to_lowercase().starts_with("sha256:") {
        s = s[7..].to_string();
    }
    s.replace(':', "").replace(' ', "").to_lowercase()
}
fn fp_match(a: &Value, b: &Value) -> bool {
    truthy(a) && truthy(b) && normalize_fp(a) == normalize_fp(b)
}

// SHA-256 (hand-written, no extra dependency)
fn sha256(data: &[u8]) -> [u8; 32] {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];
    let bitlen = (data.len() as u64) * 8;
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bitlen.to_be_bytes());
    for chunk in msg.chunks(64) {
        let mut w = [0u32; 64];
        for t in 0..16 {
            w[t] = u32::from_be_bytes([
                chunk[t * 4],
                chunk[t * 4 + 1],
                chunk[t * 4 + 2],
                chunk[t * 4 + 3],
            ]);
        }
        for t in 16..64 {
            let s0 = w[t - 15].rotate_right(7) ^ w[t - 15].rotate_right(18) ^ (w[t - 15] >> 3);
            let s1 = w[t - 2].rotate_right(17) ^ w[t - 2].rotate_right(19) ^ (w[t - 2] >> 10);
            w[t] = w[t - 16]
                .wrapping_add(s0)
                .wrapping_add(w[t - 7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for t in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[t])
                .wrapping_add(w[t]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    let mut out = [0u8; 32];
    for (i, v) in h.iter().enumerate() {
        out[i * 4..i * 4 + 4].copy_from_slice(&v.to_be_bytes());
    }
    out
}
fn b64(data: &[u8]) -> String {
    const T: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut s = String::new();
    for c in data.chunks(3) {
        let b = [c[0], *c.get(1).unwrap_or(&0), *c.get(2).unwrap_or(&0)];
        s.push(T[(b[0] >> 2) as usize] as char);
        s.push(T[(((b[0] & 3) << 4) | (b[1] >> 4)) as usize] as char);
        s.push(if c.len() > 1 {
            T[(((b[1] & 15) << 2) | (b[2] >> 6)) as usize] as char
        } else {
            '='
        });
        s.push(if c.len() > 2 {
            T[(b[2] & 63) as usize] as char
        } else {
            '='
        });
    }
    s
}
fn bytes_of(v: &Value) -> Vec<u8> {
    match v.as_array() {
        Some(a) => a
            .iter()
            .map(|x| match x {
                Value::Bool(b) => {
                    if *b {
                        1
                    } else {
                        0
                    }
                }
                Value::Number(n) => (n.as_f64().unwrap_or(0.0) as i64 & 0xFF) as u8,
                _ => 0,
            })
            .collect(),
        None => vec![],
    }
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "build_banner" => build_banner(get(i, "sysinfo")),
        "session_username" => {
            let s = get(i, "session");
            if s.is_string() {
                s.clone()
            } else if s.is_object() {
                s.get("username").cloned().unwrap_or(Value::Null)
            } else {
                Value::Null
            }
        }
        "session_owned" => {
            let e = get(i, "entry");
            if !e.is_object() {
                json!(false)
            } else {
                let creator = e.get("creator").cloned().unwrap_or(Value::Null);
                json!(!truthy(&creator) || creator == *get(i, "username"))
            }
        }
        "ws_origin_allowed" => {
            let o = get(i, "origin");
            match o.as_str() {
                Some(s) if !s.trim().is_empty() => {
                    let t = s.trim();
                    let netloc = match t.find("://") {
                        Some(p) => {
                            let rest = &t[p + 3..];
                            let end = rest
                                .find(|c| c == '/' || c == '?' || c == '#')
                                .unwrap_or(rest.len());
                            &rest[..end]
                        }
                        None => "",
                    };
                    json!(Value::String(netloc.to_string()) == *get(i, "netloc"))
                }
                _ => json!(true),
            }
        }
        "require_auth_decision" => {
            if get(i, "session").is_null() {
                json!([false, 401, "未登录"])
            } else {
                json!([true, get(i, "session")])
            }
        }
        "ticket_create" => ticket_create(i),
        "ticket_consume" => {
            let (user, out) = ticket_consume_map(
                tickets_obj(get(i, "tickets")),
                get(i, "ticket"),
                num_or0(get(i, "now")),
            );
            json!([user, Value::Object(out)])
        }
        "ws_auth_decision" => {
            let cookie = get(i, "cookie_session");
            if truthy(cookie) {
                json!([cookie, Value::Null, Value::Object(tickets_obj(get(i, "tickets")))])
            } else {
                let offered: Vec<String> = match get(i, "protocols").as_str() {
                    Some(s) => s
                        .split(',')
                        .map(|p| p.trim().to_string())
                        .filter(|p| !p.is_empty())
                        .collect(),
                    None => vec![],
                };
                let sess = tickets_obj(get(i, "sessions"));
                let mut result: Option<Value> = None;
                for proto in &offered {
                    if let Some(v) = sess.get(proto) {
                        result = Some(json!([
                            v,
                            proto,
                            Value::Object(tickets_obj(get(i, "tickets")))
                        ]));
                        break;
                    }
                }
                if result.is_none() {
                    let mut cur = tickets_obj(get(i, "tickets"));
                    for proto in &offered {
                        if let Some(suffix) = proto.strip_prefix("mbot-ticket-") {
                            let (user, next) = ticket_consume_map(
                                cur,
                                &Value::String(suffix.to_string()),
                                num_or0(get(i, "now")),
                            );
                            cur = next;
                            if truthy(&user) {
                                result = Some(json!([user, proto, Value::Object(cur.clone())]));
                                break;
                            }
                        }
                    }
                    if result.is_none() {
                        result = Some(json!([Value::Null, Value::Null, Value::Object(cur)]));
                    }
                }
                result.unwrap()
            }
        }
        "host_key_error_message" => {
            let (host, port, fp, kt) = (
                py_str(get(i, "host")),
                py_str(get(i, "port")),
                py_str(get(i, "fp")),
                py_str(get(i, "key_type")),
            );
            if get(i, "kind").as_str() == Some("changed") {
                json!(format!(
                    "主机密钥已变更：{}:{}（{} {}），请核对后确认是否替换",
                    host, port, kt, fp
                ))
            } else {
                json!(format!(
                    "未知主机密钥：{}:{}（{} {}），请核对指纹后确认",
                    host, port, kt, fp
                ))
            }
        }
        "host_key_fingerprints" => {
            let digest = sha256(&bytes_of(get(i, "raw_bytes")));
            let sha = format!("SHA256:{}", b64(&digest).trim_end_matches('='));
            let md5 = bytes_of(get(i, "md5_bytes"))
                .iter()
                .map(|b| format!("{:02x}", b))
                .collect::<Vec<_>>()
                .join(":");
            json!({"sha256": sha, "md5": md5})
        }
        "pending_filter" => {
            let now = num_or0(get(i, "now"));
            let mut out = Map::new();
            if let Some(data) = get(i, "data").as_object() {
                for (k, rec) in data {
                    if !rec.is_object() {
                        continue;
                    }
                    match rec.get("expires") {
                        Some(Value::Number(n)) => {
                            if n.as_f64().map(|e| e > now).unwrap_or(false) {
                                out.insert(k.clone(), rec.clone());
                            }
                        }
                        _ => {}
                    }
                }
            }
            Value::Object(out)
        }
        "pending_record" => {
            let now = num_or0(get(i, "now"));
            let key = format!("{}:{}", py_str(get(i, "host")), py_str(get(i, "port")));
            json!([key, {
                "host": get(i,"host"), "port": get(i,"port"),
                "key_b64": get(i,"key_b64"), "key_type": get(i,"key_type"),
                "fingerprint": get(i,"fp"), "md5_fingerprint": get(i,"md5"),
                "expires": num_value(now + 600.0)
            }])
        }
        "pending_take" => {
            let mut out = tickets_obj(get(i, "records"));
            let key = format!("{}:{}", py_str(get(i, "host")), py_str(get(i, "port")));
            let rec = out.get(&key).cloned();
            match rec {
                Some(r)
                    if r.is_object()
                        && r.get("fingerprint").cloned().unwrap_or(Value::Null)
                            == *get(i, "fp") =>
                {
                    out.remove(&key);
                    if truthy(get(i, "rebuild_ok")) {
                        json!([r, Value::Object(out)])
                    } else {
                        json!([Value::Null, Value::Object(out)])
                    }
                }
                _ => json!([Value::Null, Value::Object(out)]),
            }
        }
        "pending_list" => {
            let now = num_or0(get(i, "now"));
            let mut out = vec![];
            if let Some(records) = get(i, "records").as_object() {
                let mut keys: Vec<&String> = records.keys().collect();
                keys.sort();
                for k in keys {
                    let rec = &records[k];
                    if !rec.is_object() {
                        continue;
                    }
                    let exp = num_or0(rec.get("expires").unwrap_or(&Value::Null));
                    out.push(json!({
                        "host": rec.get("host").cloned().unwrap_or(Value::Null),
                        "port": rec.get("port").cloned().unwrap_or(Value::Null),
                        "key_type": rec.get("key_type").cloned().unwrap_or(Value::Null),
                        "fingerprint": rec.get("fingerprint").cloned().unwrap_or(Value::Null),
                        "md5_fingerprint": rec.get("md5_fingerprint").cloned().unwrap_or(Value::Null),
                        "expires_in_seconds": (exp - now) as i64
                    }));
                }
            }
            Value::Array(out)
        }
        "normalize_fingerprint" => json!(normalize_fp(get(i, "fp"))),
        "fingerprints_match" => json!(fp_match(get(i, "a"), get(i, "b"))),
        "expected_host_record" => {
            if !truthy(get(i, "host")) || !truthy(get(i, "fp")) {
                json!([false, "host 与 fingerprint 必填"])
            } else {
                let source = get(i, "source");
                json!([true, {
                    "host": get(i,"host"),
                    "port": int_approx(get(i,"port")).map(|v| json!(v)).unwrap_or(Value::Null),
                    "fingerprint": get(i,"fp"),
                    "source": if truthy(source) { source.clone() } else { json!("manual") },
                    "instance": get(i,"instance"),
                    "created_at": get(i,"now")
                }])
            }
        }
        "classify_mismatch" => json!([
            {"code":"reinstall","zh":"主机刚重装 / DD / 换系统，主机密钥重新生成了","en":"Host was reinstalled / DD / OS replaced, host key was regenerated"},
            {"code":"ip_reused","zh":"公网 IP 被回收重分，连到了另一台主机","en":"Public IP was recycled and reassigned to another host"},
            {"code":"mitm","zh":"中间人拦截，正在冒充这台主机","en":"Man-in-the-middle intercepting and impersonating this host"}
        ]),
        "known_hosts_name" => {
            if int_approx(get(i, "port")) == Some(22) {
                json!(py_str(get(i, "host")))
            } else {
                json!(format!(
                    "[{}]:{}",
                    py_str(get(i, "host")),
                    py_str(get(i, "port"))
                ))
            }
        }
        "known_hosts_write" => {
            let mut cur: Vec<Value> = get(i, "lines").as_array().cloned().unwrap_or_default();
            let name = get(i, "name");
            let is_hit = |ln: &Value| -> bool {
                match ln.as_str() {
                    Some(s) if !s.trim().is_empty() => {
                        s.trim().split_whitespace().next()
                            .map(|p| Value::String(p.to_string()) == *name)
                            .unwrap_or(false)
                    }
                    _ => false,
                }
            };
            let has_hit = cur.iter().any(&is_hit);
            if has_hit && !truthy(get(i, "replace")) {
                json!([false, cur])
            } else {
                if has_hit {
                    cur.retain(|ln| !is_hit(ln));
                }
                cur.push(json!(format!(
                    "{} {} {}\n",
                    py_str(name),
                    py_str(get(i, "key_type")),
                    py_str(get(i, "key_b64"))
                )));
                json!([true, cur])
            }
        }
        "confirm_host_decision" => {
            if !truthy(get(i, "taken")) || !truthy(get(i, "written")) {
                json!([false])
            } else if truthy(get(i, "expected_fp"))
                && !fp_match(get(i, "expected_fp"), get(i, "record_fp"))
            {
                json!([true, "clear_expected"])
            } else {
                json!([true])
            }
        }
        "gateway_host_decision" => {
            let entries: Vec<Value> =
                get(i, "stored").as_array().cloned().unwrap_or_default();
            let pass = entries.iter().any(|e| {
                e.is_object()
                    && e.get("name").cloned().unwrap_or(Value::Null)
                        == *get(i, "actual_name")
                    && e.get("b64").cloned().unwrap_or(Value::Null)
                        == *get(i, "actual_b64")
            });
            if pass {
                json!(["pass"])
            } else if !entries.is_empty() {
                json!(["changed", get(i, "first_fp")])
            } else {
                json!(["unknown"])
            }
        }
        "missing_host_decision" => {
            if truthy(get(i, "expected_fp")) {
                if fp_match(get(i, "expected_fp"), get(i, "fp")) {
                    json!(["auto_write"])
                } else {
                    json!(["pending", "changed", "reasons"])
                }
            } else if truthy(get(i, "auto_trust")) {
                json!(["auto_write"])
            } else {
                json!(["pending", "unknown"])
            }
        }
        "hosts_parse" => {
            if !truthy(get(i, "exists")) {
                json!([])
            } else {
                match get(i, "data") {
                    Value::Object(o) => match o.get("hosts") {
                        Some(Value::Array(a)) => Value::Array(a.clone()),
                        _ => json!([]),
                    },
                    Value::Array(a) => Value::Array(a.clone()),
                    _ => json!([]),
                }
            }
        }
        "get_host" => {
            let mut found = Value::Null;
            if let Some(hosts) = get(i, "hosts").as_array() {
                for rec in hosts {
                    let rid = if rec.is_object() {
                        rec.get("id").cloned().unwrap_or(Value::Null)
                    } else {
                        Value::Null
                    };
                    if py_str(&rid) == py_str(get(i, "id")) {
                        found = rec.clone();
                        break;
                    }
                }
            }
            found
        }
        "ssh_constants" => json!({
            "connect_timeout":10,"banner_timeout":10,"buffer_lines":1000,
            "max_sessions":20,"idle_minutes":30,"grace_seconds":5,
            "cleanup_interval":60,"poll_interval":0.02,"ticket_ttl":60,
            "ticket_prefix":"mbot-ticket-","pending_ttl":600,
            "banner_command":"uname -a; uptime; df -h /; free -h",
            "cookie_name":"mbot_session"
        }),
        _ => return None,
    })
}

fn main() {
    let mut input = String::new();
    let _ = std::io::stdin().read_to_string(&mut input);
    if input.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&input);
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
    fn banner_shape() {
        let b = build_banner(&json!("a\nb\nc"));
        let s = b.as_str().unwrap();
        assert!(s.starts_with("\n\x1b[1;36m__"));
        assert!(s.contains("\x1b[33ma\x1b[0m"));
        assert!(s.ends_with("\n\n"));
    }
    #[test]
    fn sha256_abc() {
        let r = dispatch(
            "host_key_fingerprints",
            &json!({"raw_bytes":[97,98,99],"md5_bytes":[0,255]}),
        )
        .unwrap();
        assert_eq!(
            r["sha256"],
            "SHA256:ungWv48Bz+pBQUDeXa4iI7ADYaOWF3qctBD/YfIAFa0"
        );
        assert_eq!(r["md5"], "00:ff");
    }
    #[test]
    fn fp_normalize() {
        assert!(fp_match(&json!("SHA256:AbC"), &json!("a b c")));
        assert!(!fp_match(&json!(""), &json!("")));
    }
    #[test]
    fn ticket_roundtrip() {
        let created = dispatch(
            "ticket_create",
            &json!({"tickets":{},"ticket":"t","username":"alice","now":100}),
        )
        .unwrap();
        let consumed = dispatch(
            "ticket_consume",
            &json!({"tickets":created[0],"ticket":"t","now":159}),
        )
        .unwrap();
        assert_eq!(consumed[0], "alice");
    }
}
