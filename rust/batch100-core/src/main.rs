// Batch100 pure logic core: handlers_client first part SSH host-key
// fallback / command execution (VERSION 3.52, zh). Python spec mirror;
// shadow pool only. stdin/stdout JSON, schema_version=1.
// No network/file/env/time. SHA256/MD5/base64 hand-written.
use serde_json::{json, Map, Value};
use std::io::{self, Read};

type Obj = Map<String, Value>;

fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::String(t)) => t.clone(),
        Some(Value::Number(n)) => {
            if let Some(f) = n.as_f64() {
                if n.is_f64() && f == f.trunc() && f.abs() < 1e15 {
                    return format!("{:.1}", f);
                }
            }
            n.to_string()
        }
        Some(other) => other.to_string(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(t)) => !t.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d<'a>(v: Option<&'a Value>) -> Option<&'a Obj> {
    match v { Some(Value::Object(o)) => Some(o), _ => None }
}
fn lst<'a>(v: Option<&'a Value>) -> Vec<&'a Value> {
    match v { Some(Value::Array(a)) => a.iter().collect(), _ => Vec::new() }
}
fn get<'a>(o: Option<&'a Obj>, k: &str) -> Option<&'a Value> { o.and_then(|m| m.get(k)) }
fn or_v<'a>(vals: &[Option<&'a Value>]) -> Option<&'a Value> {
    for v in vals { if truthy(*v) { return *v; } }
    None
}
fn or_s(vals: &[Option<&Value>], default: &str) -> String {
    match or_v(vals) { Some(v) => s(Some(v)), None => default.to_string() }
}
fn num(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1.0 } else { 0.0 }),
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::String(t)) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn btn(text: String, cb: String) -> Value { json!({"text": text, "callback_data": cb}) }
fn back_row() -> Value { json!([btn("⬅️ 返回".into(), "o:menu".into())]) }
fn ret(action: &str, text: String, keyboard: Vec<Value>, calls: Vec<Value>,
       logs: Vec<Value>, extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("ok".into(), json!(true));
    o.insert("action".into(), json!(action));
    o.insert("text".into(), json!(text));
    o.insert("keyboard".into(), json!(keyboard));
    o.insert("calls".into(), json!(calls));
    o.insert("logs".into(), json!(logs));
    for (k, v) in extra { o.insert(k.into(), v); }
    Value::Object(o)
}
fn parse_idx(raw: &str) -> Option<i64> { raw.trim().parse::<i64>().ok() }
fn py_norm(len: usize, idx: Option<i64>) -> Option<usize> {
    let i = idx?;
    let l = len as i64;
    if i < -l || i >= l { None } else { Some(if i < 0 { (l + i) as usize } else { i as usize }) }
}
fn int_or_float(f: f64) -> Value {
    if f == f.trunc() && f.abs() < 9e15 { json!(f as i64) } else { json!(f) }
}

const COMMAND_TIMEOUT: i64 = 30;
const CONNECT_TIMEOUT: i64 = 10;
const CHUNK_SIZE: usize = 4000;
const MAX_TOTAL: usize = 20000;
const PENDING_TTL: i64 = 600;
const DANGEROUS: [(&str, &str); 10] = [
    ("rm_rf_root", r"\brm\s+-[a-z]*(?:r[a-z]*f|f[a-z]*r)[a-z]*\s+/(?:\s|$)"),
    ("mkfs", r"\bmkfs(?:\.[a-z0-9]+)?\b"),
    ("dd_device", r"\bdd\b[^|;]*\bof=/dev/"),
    ("shutdown", r"\b(?:shutdown|poweroff|halt)\b"),
    ("reboot", r"\breboot\b"),
    ("fork_bomb", r":\(\)\s*\{\s*:\|:&\s*\}\s*;\s*:"),
    ("chmod_root", r"\bchmod\s+(?:-R\s+)?0?777\s+/(?:\s|$)"),
    ("chown_root", r"\bchown\s+-R\s+\S+\s+/(?:\s|$)"),
    ("kill_all", r"\bkill(?:all)?\s+-9\s+(?:-1\b|\S)"),
    ("wipe_disk", r"\b(?:wipefs|shred)\b[^|;]*/dev/"),
];
const SSH_KEY_TYPES: [&str; 7] = ["ssh-rsa", "ssh-ed25519",
    "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com"];
const PROXY_SCHEMES: [&str; 3] = ["http", "https", "socks5"];
const REQUIRED_OCI_KEYS: [&str; 5] = ["user", "fingerprint", "tenancy",
    "region", "key_file"];
const UPLOAD_EXTENSIONS: [&str; 6] = [".pem", ".key", ".pub", ".txt",
    ".json", ".conf"];
const CLEAR_KEYS: [&str; 8] = ["cmd_hosts", "cmd_host_idx", "cmd_awaiting",
    "hk_pending", "pending_action", "pending", "draft", "selected"];

// --- SHA256 (hand-written) ---
fn sha256(data: &[u8]) -> [u8; 32] {
    const K: [u32; 64] = [
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,
        0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,
        0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,
        0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,
        0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,
        0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,
        0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,
        0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,
        0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
    let mut h: [u32; 8] = [0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
        0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19];
    let bitlen = (data.len() as u64) * 8;
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 { msg.push(0); }
    msg.extend_from_slice(&bitlen.to_be_bytes());
    for chunk in msg.chunks(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([chunk[i*4], chunk[i*4+1],
                chunk[i*4+2], chunk[i*4+3]]);
        }
        for i in 16..64 {
            let s0 = w[i-15].rotate_right(7) ^ w[i-15].rotate_right(18)
                ^ (w[i-15] >> 3);
            let s1 = w[i-2].rotate_right(17) ^ w[i-2].rotate_right(19)
                ^ (w[i-2] >> 10);
            w[i] = w[i-16].wrapping_add(s0).wrapping_add(w[i-7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut dd, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11)
                ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh.wrapping_add(s1).wrapping_add(ch)
                .wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13)
                ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g; g = f; f = e; e = dd.wrapping_add(t1);
            dd = c; c = b; b = a; a = t1.wrapping_add(t2);
        }
        for (i, v) in [a, b, c, dd, e, f, g, hh].iter().enumerate() {
            h[i] = h[i].wrapping_add(*v);
        }
    }
    let mut out = [0u8; 32];
    for i in 0..8 { out[i*4..i*4+4].copy_from_slice(&h[i].to_be_bytes()); }
    out
}
// --- MD5 (hand-written, for fingerprint fallback only) ---
fn md5(data: &[u8]) -> [u8; 16] {
    const S: [u32; 64] = [7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,
        5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,
        4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,
        6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21];
    const K: [u32; 64] = [
        0xd76aa478,0xe8c7b756,0x242070db,0xc1bdceee,0xf57c0faf,0x4787c62a,
        0xa8304613,0xfd469501,0x698098d8,0x8b44f7af,0xffff5bb1,0x895cd7be,
        0x6b901122,0xfd987193,0xa679438e,0x49b40821,0xf61e2562,0xc040b340,
        0x265e5a51,0xe9b6c7aa,0xd62f105d,0x02441453,0xd8a1e681,0xe7d3fbc8,
        0x21e1cde6,0xc33707d6,0xf4d50d87,0x455a14ed,0xa9e3e905,0xfcefa3f8,
        0x676f02d9,0x8d2a4c8a,0xfffa3942,0x8771f681,0x6d9d6122,0xfde5380c,
        0xa4beea44,0x4bdecfa9,0xf6bb4b60,0xbebfbc70,0x289b7ec6,0xeaa127fa,
        0xd4ef3085,0x04881d05,0xd9d4d039,0xe6db99e5,0x1fa27cf8,0xc4ac5665,
        0xf4292244,0x432aff97,0xab9423a7,0xfc93a039,0x655b59c3,0x8f0ccc92,
        0xffeff47d,0x85845dd1,0x6fa87e4f,0xfe2ce6e0,0xa3014314,0x4e0811a1,
        0xf7537e82,0xbd3af235,0x2ad7d2bb,0xeb86d391];
    let (mut a0, mut b0, mut c0, mut d0) =
        (0x67452301u32, 0xefcdab89u32, 0x98badcfeu32, 0x10325476u32);
    let bitlen = (data.len() as u64) * 8;
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 { msg.push(0); }
    msg.extend_from_slice(&bitlen.to_le_bytes());
    for chunk in msg.chunks(64) {
        let mut m = [0u32; 16];
        for i in 0..16 {
            m[i] = u32::from_le_bytes([chunk[i*4], chunk[i*4+1],
                chunk[i*4+2], chunk[i*4+3]]);
        }
        let (mut a, mut b, mut c, mut dd) = (a0, b0, c0, d0);
        for i in 0..64 {
            let (f, g) = match i / 16 {
                0 => ((b & c) | ((!b) & dd), i),
                1 => ((dd & b) | ((!dd) & c), (5 * i + 1) % 16),
                2 => (b ^ c ^ dd, (3 * i + 5) % 16),
                _ => (c ^ (b | !dd), (7 * i) % 16),
            };
            let tmp = dd; dd = c; c = b;
            b = b.wrapping_add(a.wrapping_add(f).wrapping_add(K[i])
                .wrapping_add(m[g]).rotate_left(S[i]));
            a = tmp;
        }
        a0 = a0.wrapping_add(a); b0 = b0.wrapping_add(b);
        c0 = c0.wrapping_add(c); d0 = d0.wrapping_add(dd);
    }
    let mut out = [0u8; 16];
    for (i, v) in [a0, b0, c0, d0].iter().enumerate() {
        out[i*4..i*4+4].copy_from_slice(&v.to_le_bytes());
    }
    out
}
fn b64_encode(data: &[u8]) -> String {
    const T: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for ch in data.chunks(3) {
        let b = [ch[0], *ch.get(1).unwrap_or(&0), *ch.get(2).unwrap_or(&0)];
        let n = ((b[0] as u32) << 16) | ((b[1] as u32) << 8) | b[2] as u32;
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if ch.len() > 1 { T[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if ch.len() > 2 { T[n as usize & 63] as char } else { '=' });
    }
    out
}

fn host_port(inp: &Obj, host_obj: Option<&Obj>) -> (String, i64) {
    let host_obj = host_obj.or_else(|| d(inp.get("host")));
    let host_str = match inp.get("host") {
        Some(Value::String(t)) => Some(t.as_str()),
        _ => None,
    };
    let host = match or_v(&[get(host_obj, "host"), get(host_obj, "ip"),
                            get(host_obj, "address")]) {
        Some(v) => s(Some(v)),
        None => host_str.unwrap_or("").to_string(),
    };
    let port_v = or_v(&[inp.get("port"), get(host_obj, "port")]);
    let port = match port_v {
        Some(v) => num(Some(v)).map(|f| f as i64).unwrap_or(22),
        None => 22,
    };
    (host, port)
}
fn classify_kind(inp: &Obj) -> &'static str {
    let kind = or_s(&[inp.get("kind"), inp.get("reason"),
                      inp.get("classification")], "");
    match kind.as_str() {
        "reinstall" => return "reinstall",
        "ip_reused" => return "ip_reused",
        "mitm" => return "mitm",
        _ => {}
    }
    if truthy(inp.get("reinstall")) || kind.contains("reinstall") {
        return "reinstall";
    }
    if truthy(inp.get("ip_reused")) || kind.contains("reused") {
        return "ip_reused";
    }
    "mitm"
}
fn classify_labels(kind: &str) -> (&'static str, &'static str) {
    match kind {
        "reinstall" => ("系统重装", "OS reinstall"),
        "ip_reused" => ("IP 被其他机器复用", "IP reused by another host"),
        _ => ("中间人攻击", "man-in-the-middle attack"),
    }
}
fn fallback_classify(inp: &Obj) -> Value {
    let kind = classify_kind(inp);
    let (zh, en) = classify_labels(kind);
    let lang = or_s(&[inp.get("lang")], "zh");
    let label = if lang == "en" { en } else { zh };
    let reasons: Vec<Value> = ["reinstall", "ip_reused", "mitm"].iter()
        .map(|k| { let (z, e) = classify_labels(k);
                   json!(if lang == "en" { e } else { z }) }).collect();
    ret("fallback_classify", label.into(), vec![], vec![], vec![],
        vec![("kind", json!(kind)), ("label_zh", json!(zh)),
             ("label_en", json!(en)), ("reasons", json!(reasons))])
}
fn fallback_unknown_text(inp: &Obj) -> Value {
    let (host, port) = host_port(inp, None);
    let fp = or_s(&[inp.get("fingerprint")], "");
    let kt = or_s(&[inp.get("key_type")], "");
    let expected = inp.get("expected").cloned().unwrap_or(Value::Null);
    let text = format!("🔐 首次连接 {}:{}\n密钥类型：{}\n指纹：{}\n核对指纹无误后点确认信任。",
        host, port, if kt.is_empty() { "?" } else { &kt },
        if fp.is_empty() { "?" } else { &fp });
    ret("fallback_unknown_text", text, vec![], vec![], vec![],
        vec![("host", json!(host)), ("port", json!(port)),
             ("fingerprint", json!(fp)), ("key_type", json!(kt)),
             ("expected", expected), ("changed", json!(false)),
             ("kind", json!("unknown"))])
}
fn fallback_changed_text(inp: &Obj) -> Value {
    let (host, port) = host_port(inp, None);
    let fp = or_s(&[inp.get("fingerprint")], "");
    let kt = or_s(&[inp.get("key_type")], "");
    let expected = or_s(&[inp.get("expected")], "");
    let kind = classify_kind(inp);
    let (zh, _) = classify_labels(kind);
    let text = format!("⚠️ 主机密钥已变更 {}:{}\n密钥类型：{}\n原指纹：{}\n新指纹：{}\n可能原因：{}\n请勿直接确认，先核实服务器是否重装或 IP 是否被复用。",
        host, port, if kt.is_empty() { "?" } else { &kt },
        if expected.is_empty() { "?" } else { &expected },
        if fp.is_empty() { "?" } else { &fp }, zh);
    ret("fallback_changed_text", text, vec![], vec![], vec![],
        vec![("host", json!(host)), ("port", json!(port)),
             ("fingerprint", json!(fp)), ("key_type", json!(kt)),
             ("expected", if expected.is_empty() { Value::Null }
                          else { json!(expected) }),
             ("changed", json!(true)), ("kind", json!(kind))])
}
fn raw_bytes(inp: &Obj) -> Vec<u8> {
    let raw = inp.get("raw_bytes").or_else(|| inp.get("raw"));
    match raw {
        Some(Value::Array(a)) => a.iter().filter_map(|x| match x {
            Value::Number(n) => n.as_f64().map(|f| (f as i64 & 0xFF) as u8),
            _ => None }).collect(),
        Some(Value::String(t)) => t.as_bytes().to_vec(),
        _ => Vec::new(),
    }
}
fn fallback_fingerprint(inp: &Obj) -> Value {
    let raw = raw_bytes(inp);
    let sha = format!("SHA256:{}",
        b64_encode(&sha256(&raw)).trim_end_matches('='));
    let md5_raw = inp.get("md5_bytes").or_else(|| inp.get("md5"));
    let md5 = match md5_raw {
        Some(Value::Array(a)) => a.iter().filter_map(|x| match x {
            Value::Number(n) => n.as_f64()
                .map(|f| format!("{:02x}", f as i64 & 0xFF)),
            _ => None }).collect::<Vec<_>>().join(":"),
        Some(Value::String(t)) if !t.is_empty() => {
            let h: String = t.replace(':', "").to_lowercase();
            let chars: Vec<char> = h.chars().collect();
            let mut parts = Vec::new();
            let mut i = 0;
            while i + 1 < chars.len() {
                parts.push(format!("{}{}", chars[i], chars[i + 1]));
                i += 2;
            }
            parts.join(":")
        }
        _ => md5(&raw).iter().map(|b| format!("{:02x}", b))
            .collect::<Vec<_>>().join(":"),
    };
    ret("fallback_fingerprint", sha.clone(), vec![], vec![], vec![],
        vec![("sha256", json!(sha)), ("md5", json!(md5)),
             ("fingerprint", json!(sha))])
}
fn fallback_record_pending(inp: &Obj) -> Value {
    let now = num(inp.get("now")).unwrap_or(0.0);
    let (host, port) = host_port(inp, None);
    let stage = or_s(&[inp.get("error_stage")], "");
    let mut records = Map::new();
    if stage != "read" && !truthy(inp.get("read_error")) {
        if let Some(Value::Object(recs)) = inp.get("records") {
            for (k, v) in recs {
                if let Value::Object(entry) = v {
                    if num(entry.get("expires")).unwrap_or(0.0) > now {
                        records.insert(k.clone(), v.clone());
                    }
                }
            }
        }
    }
    let key = format!("{}:{}", host, port);
    let expires = now + PENDING_TTL as f64;
    let entry = json!({"host": host, "port": port,
        "key_b64": or_s(&[inp.get("key_b64")], ""),
        "key_type": or_s(&[inp.get("key_type")], ""),
        "fingerprint": or_s(&[inp.get("fingerprint")], ""),
        "md5": or_s(&[inp.get("md5")], ""),
        "expires": int_or_float(expires)});
    records.insert(key.clone(), entry.clone());
    let written = stage != "write" && stage != "other";
    let fp = or_s(&[inp.get("fingerprint")], "");
    ret("fallback_record_pending", fp.clone(), vec![],
        vec![json!({"call": "flock", "mode": "exclusive"}),
             json!({"call": "write_tmp", "chmod": "600"}),
             json!({"call": "replace"})], vec![],
        vec![("records", Value::Object(records)), ("key", json!(key)),
             ("entry", entry), ("expires", int_or_float(expires)),
             ("written", json!(written)), ("fingerprint", json!(fp))])
}
fn fp_match(a: Option<&Value>, b: Option<&Value>) -> bool {
    truthy(a) && truthy(b)
        && s(a).trim_end_matches('=') == s(b).trim_end_matches('=')
}
fn fallback_match(inp: &Obj) -> Value {
    let v = fp_match(inp.get("a"), inp.get("b"));
    ret("fallback_match", if v { "True".into() } else { "False".into() },
        vec![], vec![], vec![], vec![("value", json!(v))])
}
fn fallback_expected(_inp: &Obj) -> Value {
    ret("fallback_expected", String::new(), vec![], vec![], vec![],
        vec![("value", Value::Null), ("expected", Value::Null)])
}
fn fallback_write_known(inp: &Obj) -> Value {
    let (host, port) = host_port(inp, None);
    let kt = or_s(&[inp.get("key_type")], "");
    let key_b64 = or_s(&[inp.get("key_b64")], "");
    let replace = truthy(inp.get("replace"));
    let name = if port == 22 { host.clone() }
               else { format!("[{}]:{}", host, port) };
    let line = format!("{} {} {}", name, kt, key_b64).trim().to_string();
    let mut lines: Vec<String> = match inp.get("existing") {
        Some(Value::String(t)) => t.lines().map(|x| x.to_string()).collect(),
        _ => lst(inp.get("existing")).iter().map(|x| s(Some(x))).collect(),
    };
    let same_name = |ln: &String| ln.split_whitespace().next() == Some(name.as_str());
    let has_same = lines.iter().any(&same_name);
    if has_same && !replace {
        return ret("fallback_write_known", String::new(), vec![], vec![],
            vec![], vec![("written", json!(false)), ("name", json!(name)),
                ("line", json!(line)), ("lines", json!(lines)),
                ("content", json!(lines.join("\n")))]);
    }
    if has_same { lines.retain(|ln| !same_name(ln)); }
    lines.push(line.clone());
    let content = lines.join("\n") + "\n";
    ret("fallback_write_known", line.clone(), vec![],
        vec![json!({"call": "write_tmp", "chmod": "600"}),
             json!({"call": "replace"})], vec![],
        vec![("written", json!(true)), ("name", json!(name)),
             ("line", json!(line)), ("lines", json!(lines)),
             ("content", json!(content))])
}
fn fallback_policy(inp: &Obj) -> Value {
    let (host, port) = host_port(inp, None);
    if truthy(inp.get("auto_trust")) || truthy(inp.get("auto")) {
        return ret("fallback_policy", "auto_trust".into(), vec![],
            vec![json!({"call": "write_known", "host": host, "port": port})],
            vec![json!(format!("auto-trust host key {}:{}", host, port))],
            vec![("policy", json!("auto_trust")), ("raised", Value::Null)]);
    }
    ret("fallback_policy", "manual".into(), vec![],
        vec![json!({"call": "record_pending", "host": host, "port": port})],
        vec![], vec![("policy", json!("manual")),
                     ("raised", json!("unknown_hostkey"))])
}
fn fallback_confirm_pending(_inp: &Obj) -> Value {
    ret("fallback_confirm_pending", "False".into(), vec![], vec![], vec![],
        vec![("value", json!(false))])
}
fn fallback_list_pending(_inp: &Obj) -> Value {
    ret("fallback_list_pending", String::new(), vec![], vec![], vec![],
        vec![("value", json!([])), ("pending", json!([]))])
}

fn handlers_client_constants(inp: &Obj) -> Value {
    let port = match inp.get("port_env") {
        Some(v) => parse_idx(&s(Some(v)))
            .filter(|p| (1..=65535).contains(p)).unwrap_or(22),
        None => 22,
    };
    let allowed: Vec<Value> = REQUIRED_OCI_KEYS.iter()
        .chain(["pass_phrase", "compartment"].iter())
        .map(|k| json!(k)).collect();
    let consts = json!({
        "command_timeout": COMMAND_TIMEOUT,
        "connect_timeout": CONNECT_TIMEOUT,
        "chunk_size": CHUNK_SIZE, "max_total": MAX_TOTAL,
        "dangerous_patterns": DANGEROUS.iter()
            .map(|(n, p)| json!({"name": n, "pattern": p}))
            .collect::<Vec<_>>(),
        "ssh_key_types": SSH_KEY_TYPES.to_vec(),
        "proxy_schemes": PROXY_SCHEMES.to_vec(),
        "required_oci_keys": REQUIRED_OCI_KEYS.to_vec(),
        "allowed_oci_keys": allowed,
        "upload_max_bytes": 64 * 1024,
        "upload_extensions": UPLOAD_EXTENSIONS.to_vec(),
        "pending_ttl": PENDING_TTL,
        "profile_regex": r"^[A-Za-z0-9_.-]+$",
        "memhog_ratio": 0.25, "memhog_sleep_ns": 1000000000i64,
        "log_path": or_s(&[inp.get("log_path")], "/var/log/mbot-client.log"),
        "default_user": "root", "default_port": port,
        "port_env_fallback": 22,
        "key_path": or_s(&[inp.get("key_path")], "~/.ssh/id_ed25519"),
    });
    let mut extra: Vec<(&str, Value)> = vec![("constants", consts.clone())];
    if let Value::Object(m) = &consts {
        // leak keys to &'static via match on known names
        for (k, v) in m {
            let key: &'static str = match k.as_str() {
                "command_timeout" => "command_timeout",
                "connect_timeout" => "connect_timeout",
                "chunk_size" => "chunk_size",
                "max_total" => "max_total",
                "dangerous_patterns" => "dangerous_patterns",
                "ssh_key_types" => "ssh_key_types",
                "proxy_schemes" => "proxy_schemes",
                "required_oci_keys" => "required_oci_keys",
                "allowed_oci_keys" => "allowed_oci_keys",
                "upload_max_bytes" => "upload_max_bytes",
                "upload_extensions" => "upload_extensions",
                "pending_ttl" => "pending_ttl",
                "profile_regex" => "profile_regex",
                "memhog_ratio" => "memhog_ratio",
                "memhog_sleep_ns" => "memhog_sleep_ns",
                "log_path" => "log_path",
                "default_user" => "default_user",
                "default_port" => "default_port",
                "port_env_fallback" => "port_env_fallback",
                "key_path" => "key_path",
                _ => continue,
            };
            extra.push((key, v.clone()));
        }
    }
    ret("handlers_client_constants", String::new(), vec![], vec![], vec![],
        extra)
}
fn client_reply_helpers(inp: &Obj) -> Value {
    let mut pending = d(inp.get("pending")).cloned().unwrap_or_default();
    let mut cleared = Vec::new();
    for k in CLEAR_KEYS {
        if pending.remove(k).is_some() { cleared.push(json!(k)); }
    }
    let query = d(inp.get("query"));
    let data = or_s(&[inp.get("callback_data"), get(query, "data"),
                      inp.get("data")], "");
    let text = or_s(&[inp.get("text")], "");
    let kb: Vec<Value> = match inp.get("keyboard") {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    };
    ret("client_reply_helpers", text, kb,
        vec![json!({"call": "menu_tracker_reply"})], vec![],
        vec![("callback_data", json!(data)), ("cleared", json!(cleared)),
             ("pending", Value::Object(pending))])
}
fn hosts_list(inp: &Obj) -> Vec<Value> {
    if truthy(inp.get("error")) { return Vec::new(); }
    let data = inp.get("data").or_else(|| inp.get("hosts"));
    match data {
        Some(Value::Object(o)) => match o.get("hosts") {
            Some(Value::Array(a)) => a.clone(),
            _ => Vec::new(),
        },
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    }
}
fn load_hosts(inp: &Obj) -> Value {
    let hosts = hosts_list(inp);
    let count = hosts.len();
    ret("load_hosts", String::new(), vec![], vec![], vec![],
        vec![("hosts", json!(hosts)), ("count", json!(count)),
             ("value", json!(hosts))])
}
// Dangerous-command scanner: hand-written equivalent of DANGEROUS regexes
// (case-insensitive, word-boundary aware for ASCII).
fn word_positions(hay: &str, word: &str) -> Vec<usize> {
    let h: Vec<char> = hay.chars().collect();
    let w: Vec<char> = word.chars().collect();
    let mut out = Vec::new();
    if w.is_empty() || h.len() < w.len() { return out; }
    for i in 0..=(h.len() - w.len()) {
        if h[i..i + w.len()] == w[..] {
            let before_ok = i == 0 || !(h[i - 1].is_ascii_alphanumeric()
                || h[i - 1] == '_');
            let after = i + w.len();
            let after_ok = after >= h.len()
                || !(h[after].is_ascii_alphanumeric() || h[after] == '_');
            if before_ok && after_ok { out.push(i); }
        }
    }
    out
}
fn has_word(hay: &str, word: &str) -> bool {
    !word_positions(hay, word).is_empty()
}
fn tokens(cmd: &str) -> Vec<String> {
    cmd.split_whitespace().map(|t| t.to_string()).collect()
}
fn find_dangerous(cmd: &str) -> Option<&'static str> {
    let low = cmd.to_lowercase();
    let toks = tokens(&low);
    // rm_rf_root: rm -<flags with r and f> /
    for i in 0..toks.len() {
        if toks[i] == "rm" && i + 2 < toks.len() {
            let flag = &toks[i + 1];
            if flag.starts_with('-') && !flag.starts_with("--")
                && flag.contains('r') && flag.contains('f')
                && toks[i + 2] == "/" {
                return Some("rm_rf_root");
            }
        }
    }
    // mkfs[.type]
    for t in &toks {
        let base = t.trim_matches(|c: char| !c.is_ascii_alphanumeric()
            && c != '.');
        if base == "mkfs" || (base.starts_with("mkfs.")
            && base[5..].chars().all(|c| c.is_ascii_alphanumeric())
            && base.len() > 5) {
            return Some("mkfs");
        }
    }
    // dd ... of=/dev/ (no | or ; between)
    if has_word(&low, "dd") {
        if let Some(pos) = word_positions(&low, "dd").first() {
            let rest: String = low.chars().skip(*pos).collect();
            if let Some(ofpos) = rest.find("of=/dev/") {
                let between = &rest[..ofpos];
                if !between.contains('|') && !between.contains(';') {
                    return Some("dd_device");
                }
            }
        }
    }
    if has_word(&low, "shutdown") || has_word(&low, "poweroff")
        || has_word(&low, "halt") {
        return Some("shutdown");
    }
    if has_word(&low, "reboot") { return Some("reboot"); }
    // fork bomb :(){ :|:& };:
    let squashed: String = low.chars().filter(|c| !c.is_whitespace())
        .collect();
    if squashed.contains(":(){:|:&};:") { return Some("fork_bomb"); }
    // chmod [-R] 0?777 /
    for i in 0..toks.len() {
        if toks[i] == "chmod" {
            let mut j = i + 1;
            if j < toks.len() && toks[j] == "-r" { j += 1; }
            if j + 1 < toks.len()
                && (toks[j] == "777" || toks[j] == "0777")
                && toks[j + 1] == "/" {
                return Some("chmod_root");
            }
        }
    }
    // chown -R <owner> /
    for i in 0..toks.len() {
        if toks[i] == "chown" && i + 3 < toks.len()
            && toks[i + 1] == "-r" && toks[i + 3] == "/" {
            return Some("chown_root");
        }
    }
    // kill[all] -9 <target>
    for i in 0..toks.len() {
        if (toks[i] == "kill" || toks[i] == "killall")
            && i + 2 < toks.len() && toks[i + 1] == "-9"
            && !toks[i + 2].is_empty() {
            return Some("kill_all");
        }
    }
    // wipefs|shred ... /dev/
    for w in ["wipefs", "shred"] {
        if let Some(pos) = word_positions(&low, w).first() {
            let rest: String = low.chars().skip(*pos).collect();
            if let Some(devpos) = rest.find("/dev/") {
                let between = &rest[..devpos];
                if !between.contains('|') && !between.contains(';') {
                    return Some("wipe_disk");
                }
            }
        }
    }
    None
}
fn find_dangerous_command(inp: &Obj) -> Value {
    let cmd = or_s(&[inp.get("command")], "");
    let name = find_dangerous(&cmd);
    ret("find_dangerous_command", name.unwrap_or("").into(), vec![], vec![],
        vec![], vec![("value", match name { Some(n) => json!(n),
                                            None => Value::Null }),
                     ("dangerous", match name { Some(n) => json!(n),
                                                None => Value::Null }),
                     ("blocked", json!(name.is_some()))])
}
fn redact(cmd: &str) -> String {
    // (?i)\b(password|passwd|pwd)(\s*[:=]\s*|\s+)(\S+) -> \1\2***
    let chars: Vec<char> = cmd.chars().collect();
    let low: String = cmd.to_lowercase();
    let mut out = String::new();
    let mut i = 0usize;
    while i < chars.len() {
        let mut matched: Option<(usize, usize, usize)> = None;
        for kw in ["password", "passwd", "pwd"] {
            let kwlen = kw.len();
            if i + kwlen <= chars.len()
                && low.chars().skip(i).take(kwlen).collect::<String>() == kw {
                let before_ok = i == 0 || !(chars[i - 1]
                    .is_ascii_alphanumeric() || chars[i - 1] == '_');
                if !before_ok { continue; }
                let mut j = i + kwlen;
                // \s*[:=]\s*  or  \s+
                let mut k = j;
                while k < chars.len() && chars[k].is_whitespace() { k += 1; }
                if k < chars.len() && (chars[k] == ':' || chars[k] == '=') {
                    k += 1;
                    while k < chars.len() && chars[k].is_whitespace() {
                        k += 1;
                    }
                    j = k;
                } else if k > j {
                    j = k;
                } else {
                    continue;
                }
                let mut e = j;
                while e < chars.len() && !chars[e].is_whitespace() { e += 1; }
                if e > j { matched = Some((kwlen, j, e)); break; }
            }
        }
        if let Some((kwlen, j, e)) = matched {
            out.extend(&chars[i..j]);
            out.push_str("***");
            i = e;
            let _ = kwlen;
        } else {
            out.push(chars[i]);
            i += 1;
        }
    }
    out
}
fn audit_command(inp: &Obj) -> Value {
    let user = or_s(&[inp.get("user")], "root");
    let (host, _port) = host_port(inp, None);
    let cmd = or_s(&[inp.get("command")], "");
    let blocked = truthy(inp.get("blocked"));
    let given = or_s(&[inp.get("redacted")], "");
    let redacted = if given.is_empty() { redact(&cmd) } else { given };
    let verb = if blocked { "⛔ blocked" } else { "▶️ exec" };
    let log = format!("{} {}@{}: {}", verb, user, host, redacted);
    ret("audit_command", log.clone(), vec![], vec![], vec![json!(log)],
        vec![("redacted", json!(redacted)), ("blocked", json!(blocked)),
             ("user", json!(user)), ("host", json!(host))])
}
fn chunk_text(text: &str, chunk: usize, max_total: usize)
    -> (Vec<String>, bool) {
    if text.is_empty() { return (vec![String::new()], false); }
    let mut chars: Vec<char> = text.chars().collect();
    let mut truncated = false;
    if max_total > 0 && chars.len() > max_total {
        chars.truncate(max_total);
        truncated = true;
    }
    let mut full: String = chars.into_iter().collect();
    if truncated { full.push_str("\n…（输出过长，已截断）"); }
    let size = if chunk == 0 { CHUNK_SIZE } else { chunk };
    let fchars: Vec<char> = full.chars().collect();
    let chunks = fchars.chunks(size)
        .map(|c| c.iter().collect::<String>()).collect();
    (chunks, truncated)
}
fn chunk_output(inp: &Obj) -> Value {
    let text = match inp.get("text") {
        Some(v) if !matches!(v, Value::Null) => s(Some(v)),
        _ => String::new(),
    };
    let chunk = num(inp.get("chunk")).unwrap_or(CHUNK_SIZE as f64) as i64;
    let chunk = if chunk <= 0 { CHUNK_SIZE } else { chunk as usize };
    let max_total = num(inp.get("max_total")).unwrap_or(MAX_TOTAL as f64)
        as i64;
    let max_total = if max_total <= 0 { MAX_TOTAL }
                    else { max_total as usize };
    let (chunks, truncated) = chunk_text(&text, chunk, max_total);
    let count = chunks.len();
    ret("chunk_output", chunks.first().cloned().unwrap_or_default(),
        vec![], vec![], vec![],
        vec![("chunks", json!(chunks)), ("value", json!(chunks)),
             ("truncated", json!(truncated)), ("count", json!(count))])
}
fn pending_text(host: &str, port: i64, fp: &str, kt: &str, expected: &str,
                changed: bool, inp: &Obj) -> (String, &'static str) {
    if changed {
        let kind = classify_kind(inp);
        let (zh, _) = classify_labels(kind);
        let reasons = ["reinstall", "ip_reused", "mitm"].iter()
            .map(|k| classify_labels(k).0).collect::<Vec<_>>().join("、");
        (format!("⚠️ 主机密钥已变更 {}:{}\n原指纹：{}\n新指纹：{}\n可能原因：{}（当前判定：{}）\n不要直接确认，先核实服务器是否重装或 IP 是否被复用。\n确认无误后再点确认信任。",
            host, port,
            if expected.is_empty() { "?" } else { expected },
            if fp.is_empty() { "?" } else { fp }, reasons, zh), kind)
    } else {
        (format!("🔐 首次连接 {}:{}\n密钥类型：{}\n指纹：{}\n核对指纹无误后点确认信任。",
            host, port, if kt.is_empty() { "?" } else { kt },
            if fp.is_empty() { "?" } else { fp }), "unknown")
    }
}
fn hk_kb() -> Vec<Value> {
    vec![json!([btn("✅ 确认信任".into(), "hk:confirm".into()),
                btn("❌ 取消".into(), "x".into())])]
}
fn hostkey_pending_error(inp: &Obj) -> Value {
    let (host, port) = host_port(inp, None);
    let fp = or_s(&[inp.get("fingerprint")], "");
    let kt = or_s(&[inp.get("key_type")], "");
    let expected = or_s(&[inp.get("expected")], "");
    let changed = truthy(inp.get("changed")) || (!expected.is_empty()
        && !fp_match(Some(&json!(fp)), Some(&json!(expected))));
    let (text, kind) = pending_text(&host, port, &fp, &kt, &expected,
                                    changed, inp);
    let exc = json!({"type": "HostKeyPending", "host": host, "port": port,
        "fingerprint": fp, "key_type": kt,
        "expected": if expected.is_empty() { Value::Null }
                    else { json!(expected) },
        "changed": changed, "mismatch": changed, "kind": kind});
    ret("hostkey_pending_error", text, hk_kb(), vec![], vec![],
        vec![("exception", exc), ("changed", json!(changed)),
             ("mismatch", json!(changed)), ("kind", json!(kind))])
}
fn host_key_pending_text(inp: &Obj) -> Value {
    let exc_owned;
    let exc: &Obj = match inp.get("exc").or_else(|| inp.get("exception")) {
        Some(Value::Object(o)) => o,
        _ => { exc_owned = inp.clone(); &exc_owned }
    };
    // leak-free: clone needed fields before exc_owned drops via scope trick
    let (host, port) = host_port(exc, None);
    let fp = or_s(&[exc.get("fingerprint")], "");
    let kt = or_s(&[exc.get("key_type")], "");
    let expected = or_s(&[exc.get("expected")], "");
    let changed = truthy(exc.get("changed"));
    let mut merged = inp.clone();
    for (k, v) in exc { merged.insert(k.clone(), v.clone()); }
    let (text, kind) = pending_text(&host, port, &fp, &kt, &expected,
                                    changed, &merged);
    ret("host_key_pending_text", text, hk_kb(), vec![], vec![],
        vec![("changed", json!(changed)), ("kind", json!(kind))])
}
fn host_key_confirm_keyboard(_inp: &Obj) -> Value {
    ret("host_key_confirm_keyboard", String::new(), hk_kb(), vec![], vec![],
        vec![("value", json!(hk_kb()))])
}
fn new_ssh_client(inp: &Obj) -> Value {
    let (host, port) = host_port(inp, None);
    let auto = truthy(inp.get("auto")) || truthy(inp.get("auto_trust"));
    let mut calls = Vec::new();
    let mut logs = Vec::new();
    if truthy(inp.get("known_exists")) {
        calls.push(json!({"call": "load_host_keys"}));
        if truthy(inp.get("load_error")) {
            logs.push(json!("load known_hosts failed; continuing"));
        }
    }
    let policy = if auto { "auto_trust" } else { "manual" };
    calls.push(json!({"call": "set_missing_host_key_policy",
                      "policy": policy}));
    ret("new_ssh_client", policy.into(), vec![], calls, logs,
        vec![("policy", json!(policy)), ("host", json!(host)),
             ("port", json!(port))])
}

fn connect_host(inp: &Obj) -> Value {
    let host_obj = d(inp.get("host"));
    let (mut host, default_port) = if host_obj.is_some() {
        host_port(&Obj::new(), host_obj)
    } else {
        host_port(inp, None)
    };
    if host.is_empty() { host = or_s(&[inp.get("host")], ""); }
    let name = or_s(&[get(host_obj, "name"), inp.get("name")], &host);
    let username = or_s(&[get(host_obj, "username"), inp.get("username")],
                        "root");
    let key_path = or_s(&[inp.get("key_path"), get(host_obj, "key_path")],
                        "~/.ssh/id_ed25519");
    let key_missing = matches!(inp.get("key_exists"), Some(Value::Bool(false)))
        || matches!(get(host_obj, "key_exists"), Some(Value::Bool(false)));
    if key_missing {
        return ret("connect_host",
            format!("❌ 密钥文件不存在：{}", key_path), vec![], vec![], vec![],
            vec![("handled", json!(false)), ("error_stage", json!("auth")),
                 ("host", json!(host)), ("username", json!(username)),
                 ("key_path", json!(key_path))]);
    }
    let recorded = num(or_v(&[get(host_obj, "recorded_port"),
        get(host_obj, "recorded_ssh_port"), get(host_obj, "ssh_port"),
        inp.get("recorded_port")])).filter(|f| *f != 0.0)
        .map(|f| f as i64);
    let mut ports: Vec<i64> = Vec::new();
    if let Some(Value::Array(a)) = inp.get("ports") {
        for p in a {
            if let Some(f) = num(Some(p)) {
                if f != 0.0 { ports.push(f as i64); }
            }
        }
    } else {
        for p in [recorded, Some(default_port)] {
            if let Some(p) = p {
                if p != 0 && !ports.contains(&p) { ports.push(p); }
            }
        }
    }
    if ports.is_empty() {
        return ret("connect_host", "❌ 无可用 SSH 端口".into(), vec![],
            vec![], vec![],
            vec![("handled", json!(false)), ("error_stage", json!("other")),
                 ("host", json!(host)), ("username", json!(username))]);
    }
    let auto = truthy(inp.get("auto")) || truthy(inp.get("auto_trust"));
    let mut calls = vec![json!({"call": "new_ssh_client",
        "policy": if auto { "auto_trust" } else { "manual" }})];
    let mut queue: Vec<Obj> = match inp.get("attempt_results") {
        Some(Value::Object(m)) => ports.iter().map(|p| {
            match m.get(&p.to_string()) {
                Some(Value::Object(o)) => o.clone(),
                _ => Obj::new(),
            }
        }).collect(),
        _ => lst(inp.get("attempt_results")).iter()
            .map(|x| d(Some(x)).cloned().unwrap_or_default()).collect(),
    };
    let pinned = or_s(&[inp.get("pinned"), get(host_obj, "pinned")], "");
    let mut retried = false;
    let mut logs: Vec<Value> = Vec::new();
    let mut idx = 0usize;
    let mut tried: Vec<i64> = Vec::new();
    while idx < ports.len() {
        let port = ports[idx];
        tried.push(port);
        let result = if queue.is_empty() { Obj::new() }
                     else { queue.remove(0) };
        let stage = or_s(&[result.get("error_stage"),
                           result.get("status")], "success");
        if stage == "success" || stage == "ok" {
            calls.push(json!({"call": "connect", "host": host,
                "port": port, "username": username,
                "timeout": CONNECT_TIMEOUT,
                "banner_timeout": CONNECT_TIMEOUT,
                "key_filename": key_path, "look_for_keys": false,
                "allow_agent": false}));
            let instance = json!({"host": host, "name": name,
                "username": username, "port": port});
            let updated = recorded.map(|r| r != port).unwrap_or(false);
            if updated {
                calls.push(json!({"call": "backfill_port", "host": host,
                                  "port": port}));
                if truthy(inp.get("backfill_error")) {
                    logs.push(json!("backfill ssh port failed"));
                }
            }
            return ret("connect_host",
                format!("✅ 已连接 {}（{}:{}）", name, host, port),
                vec![], calls, logs,
                vec![("handled", json!(true)), ("instance", instance),
                     ("host", json!(host)), ("port", json!(port)),
                     ("username", json!(username)),
                     ("tried", json!(tried)),
                     ("host_updated", json!(updated))]);
        }
        if stage == "unknown" || stage == "changed" {
            let fp = or_s(&[result.get("fingerprint")], "");
            let kt = or_s(&[result.get("key_type")], "");
            let expected = or_s(&[result.get("expected")], "");
            let changed = stage == "changed";
            let mut merged = inp.clone();
            for (k, v) in &result { merged.insert(k.clone(), v.clone()); }
            let (text, kind) = pending_text(&host, port, &fp, &kt,
                                            &expected, changed, &merged);
            calls.push(json!({"call": "record_pending", "host": host,
                              "port": port}));
            let pending = json!({"host": host, "port": port,
                "fingerprint": fp, "key_type": kt,
                "expected": if expected.is_empty() { Value::Null }
                            else { json!(expected) },
                "changed": changed});
            return ret("connect_host", text, hk_kb(), calls, logs,
                vec![("handled", json!(false)), ("pending", pending),
                     ("error_stage", json!(stage)), ("kind", json!(kind)),
                     ("tried", json!(tried))]);
        }
        if stage == "bad_host_key" {
            let got = or_s(&[result.get("got"),
                             result.get("fingerprint")], "");
            let expected = or_s(&[result.get("expected")], "");
            if !got.is_empty() && !pinned.is_empty()
                && fp_match(Some(&json!(got)), Some(&json!(pinned)))
                && !retried {
                retried = true;
                calls.push(json!({"call": "write_known", "host": host,
                                  "port": port, "replace": true}));
                calls.push(json!({"call": "insert_host_key", "host": host,
                                  "port": port}));
                continue;
            }
            if !got.is_empty() {
                let kt = or_s(&[result.get("key_type")], "");
                let mut merged = inp.clone();
                for (k, v) in &result {
                    merged.insert(k.clone(), v.clone());
                }
                let (text, kind) = pending_text(&host, port, &got, &kt,
                                                &expected, true, &merged);
                calls.push(json!({"call": "record_pending", "host": host,
                                  "port": port}));
                let pending = json!({"host": host, "port": port,
                    "fingerprint": got, "key_type": kt,
                    "expected": if expected.is_empty() { Value::Null }
                                else { json!(expected) },
                    "changed": true});
                return ret("connect_host", text, hk_kb(), calls, logs,
                    vec![("handled", json!(false)), ("pending", pending),
                         ("error_stage", json!("changed")),
                         ("kind", json!(kind)), ("tried", json!(tried))]);
            }
            return ret("connect_host",
                format!("❌ 主机密钥校验失败 {}:{}（未取得新指纹）", host, port),
                vec![], calls, logs,
                vec![("handled", json!(false)),
                     ("error_stage", json!("changed")),
                     ("tried", json!(tried))]);
        }
        if stage == "auth" {
            return ret("connect_host",
                format!("❌ SSH 认证失败 {}@{}:{}", username, host, port),
                vec![], calls, logs,
                vec![("handled", json!(false)),
                     ("error_stage", json!("auth")),
                     ("tried", json!(tried))]);
        }
        if ["timeout", "os", "no_valid", "connection"].contains(&stage.as_str()) {
            idx += 1;
            if idx >= ports.len() {
                let hint = if recorded.is_some() { "" } else {
                    "\n提示：未记录 SSH 端口，可先确认实例 SSH 端口后重试。"
                };
                let tried_s = tried.iter().map(|p| p.to_string())
                    .collect::<Vec<_>>().join(",");
                return ret("connect_host",
                    format!("❌ 连接失败 {}（已试端口 {}）{}", host, tried_s, hint),
                    vec![], calls, logs,
                    vec![("handled", json!(false)),
                         ("error_stage", json!("timeout")),
                         ("tried", json!(tried))]);
            }
            continue;
        }
        return ret("connect_host",
            format!("❌ SSH 连接失败：{}",
                or_s(&[result.get("error_text"), result.get("error")],
                     &stage)),
            vec![], calls, logs,
            vec![("handled", json!(false)), ("error_stage", json!("ssh")),
                 ("tried", json!(tried))]);
    }
    ret("connect_host", "❌ 连接失败".into(), vec![], vec![], vec![],
        vec![("handled", json!(false)), ("error_stage", json!("timeout")),
             ("tried", json!(tried))])
}
fn mode_str(mode: Option<&Value>) -> String {
    match mode {
        None | Some(Value::Null) => "0644".into(),
        Some(Value::String(t)) => {
            let t = t.trim();
            if !t.is_empty() && t.chars().all(|c| c.is_ascii_digit()) {
                format!("{:0>4}", t)
            } else { t.to_string() }
        }
        Some(v) => {
            let mv = num(Some(v)).unwrap_or(420.0) as i64;
            let digits = mv.to_string();
            if mv >= 100 && digits.chars().all(|c| ('0'..='7').contains(&c)) {
                format!("{:0>4}", digits)
            } else {
                format!("{:04o}", mv)
            }
        }
    }
}
fn put_remote_file(inp: &Obj) -> Value {
    let path = or_s(&[inp.get("path")], "");
    let size: i64 = match inp.get("content") {
        Some(Value::String(t)) => t.len() as i64,
        _ => num(inp.get("size")).unwrap_or(0.0) as i64,
    };
    let mode = mode_str(inp.get("mode"));
    let stage = or_s(&[inp.get("error_stage")], "");
    let calls = vec![
        json!({"call": "connect"}),
        json!({"call": "sftp_open", "path": path}),
        json!({"call": "sftp_write", "bytes": size}),
        json!({"call": "chmod", "path": path, "mode": mode}),
        json!({"call": "sftp_close"}),
        json!({"call": "client_close"})];
    if stage == "remote" {
        return ret("put_remote_file",
            or_s(&[inp.get("error_text"), inp.get("error")], "remote error"),
            vec![], calls, vec![],
            vec![("handled", json!(false)), ("error_stage", json!("remote")),
                 ("path", json!(path)), ("mode", json!(mode)),
                 ("bytes", json!(size))]);
    }
    if ["ssh", "os", "other"].contains(&stage.as_str()) {
        return ret("put_remote_file",
            format!("❌ SFTP 上传失败：{}",
                or_s(&[inp.get("error_text"), inp.get("error")], &stage)),
            vec![], calls, vec![],
            vec![("handled", json!(false)), ("error_stage", json!(stage)),
                 ("path", json!(path)), ("mode", json!(mode)),
                 ("bytes", json!(size))]);
    }
    ret("put_remote_file",
        format!("✅ 已上传 {}（{} 字节，{}）", path, size, mode),
        vec![], calls, vec![],
        vec![("handled", json!(true)), ("path", json!(path)),
             ("mode", json!(mode)), ("bytes", json!(size))])
}
fn decode_output(out: Option<&Value>) -> String {
    match out {
        Some(Value::Array(a)) => {
            let bytes: Vec<u8> = a.iter().filter_map(|x| match x {
                Value::Number(n) => n.as_f64()
                    .map(|f| (f as i64 & 0xFF) as u8),
                _ => None }).collect();
            String::from_utf8_lossy(&bytes).into_owned()
        }
        Some(v) => s(Some(v)),
        None => String::new(),
    }
}
fn run_remote_command(inp: &Obj) -> Value {
    let cmd = or_s(&[inp.get("command")], "");
    let timeout_f = num(inp.get("timeout"))
        .filter(|f| *f != 0.0).unwrap_or(COMMAND_TIMEOUT as f64);
    let timeout = int_or_float(timeout_f);
    let elapsed = num(or_v(&[inp.get("elapsed"), inp.get("duration")]))
        .unwrap_or(0.0);
    let stage = or_s(&[inp.get("error_stage")], "");
    let mut calls = vec![
        json!({"call": "exec_command", "command": cmd, "timeout": timeout}),
        json!({"call": "poll", "interval": 0.05})];
    if ["auth", "ssh", "other"].contains(&stage.as_str())
        || elapsed > timeout_f {
        calls.push(json!({"call": "client_close"}));
        if elapsed > timeout_f && stage != "auth" && stage != "ssh" {
            return ret("run_remote_command",
                format!("⏰ 命令执行超时（{} 秒）", s(Some(&timeout))),
                vec![], calls, vec![],
                vec![("handled", json!(false)),
                     ("error_stage", json!("timeout")),
                     ("exception", json!("CommandTimeout")),
                     ("timeout", timeout), ("exit_status", Value::Null),
                     ("output", json!(""))]);
        }
        return ret("run_remote_command",
            format!("❌ SSH 执行失败：{}",
                or_s(&[inp.get("error_text"), inp.get("error")], &stage)),
            vec![], calls, vec![],
            vec![("handled", json!(false)), ("error_stage", json!(stage)),
                 ("exit_status", Value::Null), ("output", json!(""))]);
    }
    let output = decode_output(inp.get("output"));
    let exit_status = inp.get("exit_status").cloned().unwrap_or(json!(0));
    calls.push(json!({"call": "client_close"}));
    ret("run_remote_command", output.clone(), vec![], calls, vec![],
        vec![("handled", json!(true)), ("exit_status", exit_status),
             ("output", json!(output)), ("timeout", timeout)])
}
fn host_name(host: Option<&Obj>, idx: usize) -> String {
    or_s(&[get(host, "name"), get(host, "host"), get(host, "ip")],
         &format!("主机{}", idx + 1))
}
fn host_select_kb(hosts: &[Value]) -> Vec<Value> {
    let mut kb: Vec<Value> = hosts.iter().enumerate().map(|(i, h)| {
        json!([btn(host_name(d(Some(h)), i), format!("cmd:host:{}", i))])
    }).collect();
    kb.push(json!([btn("❌ 取消".into(), "x".into())]));
    kb
}
fn host_select_keyboard(inp: &Obj) -> Value {
    let hosts: Vec<Value> = match inp.get("hosts") {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    };
    let kb = host_select_kb(&hosts);
    let count = hosts.len();
    ret("host_select_keyboard", String::new(), kb.clone(), vec![], vec![],
        vec![("value", json!(kb)), ("count", json!(count))])
}
fn command_command(inp: &Obj) -> Value {
    let hosts: Vec<Value> = match inp.get("hosts") {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    };
    if hosts.is_empty() {
        return ret("command_command",
            "暂无已保存主机，请先在面板添加主机后再执行命令。".into(),
            vec![back_row()], vec![], vec![],
            vec![("hosts", json!([])),
                 ("store", json!({"cmd_hosts": []})),
                 ("cleared", json!(CLEAR_KEYS.to_vec()))]);
    }
    let mut lines = vec!["🖥️ 选择要执行命令的主机：".to_string()];
    for (i, h) in hosts.iter().enumerate() {
        let h = d(Some(h));
        let user = or_s(&[get(h, "username")], "root");
        let (addr, port) = host_port(&Obj::new(), h);
        lines.push(format!("{}. {}（{}@{}:{}）", i + 1, host_name(h, i),
                           user, addr, port));
    }
    ret("command_command", lines.join("\n"), host_select_kb(&hosts),
        vec![], vec![],
        vec![("hosts", json!(hosts)),
             ("store", json!({"cmd_hosts": hosts})),
             ("cleared", json!(CLEAR_KEYS.to_vec()))])
}
fn command_host_callback(inp: &Obj) -> Value {
    let data = or_s(&[inp.get("data")], "");
    let hosts: Vec<Value> = match inp.get("hosts") {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    };
    let parts: Vec<&str> = data.split(':').collect();
    if data == "cmd:done" || parts.last() == Some(&"done") {
        return ret("command_host_callback", "已结束命令模式。".into(),
            vec![back_row()], vec![], vec![],
            vec![("handled", json!(true)),
                 ("cleared", json!(CLEAR_KEYS.to_vec())),
                 ("pending", json!({}))]);
    }
    if parts.len() != 3 || parts[1] != "host" {
        return ret("command_host_callback", "参数错误，请重新打开菜单。".into(),
            vec![back_row()], vec![], vec![],
            vec![("handled", json!(false))]);
    }
    let norm = match py_norm(hosts.len(), parse_idx(parts[2])) {
        Some(n) => n,
        None => return ret("command_host_callback",
            "主机不存在或列表已过期。".into(), vec![back_row()], vec![],
            vec![], vec![("handled", json!(false))]),
    };
    let host = d(Some(&hosts[norm]));
    let name = host_name(host, norm);
    let (addr, port) = host_port(&Obj::new(), host);
    let warn = if or_s(&[get(host, "auth")], "") == "password"
        || truthy(get(host, "password_present")) {
        "\n⚠️ 该主机为密码登录，建议改用密钥或 Web SSH。"
    } else { "" };
    let text = format!("🖥️ {}（{}:{}）{}\n直接发送要执行的命令；危险命令会被拦截。点完成结束。",
                       name, addr, port, warn);
    ret("command_host_callback", text,
        vec![json!([btn("✅ 完成".into(), "cmd:done".into())])],
        vec![], vec![],
        vec![("handled", json!(true)), ("index", json!(norm)),
             ("store", json!({"cmd_host_idx": norm,
                              "cmd_awaiting": true})),
             ("pending", json!({"cmd_host_idx": norm,
                                "cmd_awaiting": true}))])
}
fn hostkey_callback(inp: &Obj) -> Value {
    let pending = d(inp.get("pending"))
        .or_else(|| d(inp.get("hk_pending")));
    let host = or_s(&[get(pending, "host"), inp.get("host")], "");
    let port = num(or_v(&[get(pending, "port"), inp.get("port")]))
        .map(|f| f as i64).filter(|p| *p != 0).unwrap_or(22);
    let fp = or_s(&[get(pending, "fingerprint"),
                    inp.get("fingerprint")], "");
    let changed = truthy(get(pending, "changed"))
        || truthy(inp.get("changed"));
    if host.is_empty() || fp.is_empty() {
        return ret("hostkey_callback", "确认已过期，请重新连接。".into(),
            vec![back_row()], vec![json!({"call": "answer"})], vec![],
            vec![("handled", json!(false))]);
    }
    let ok = inp.get("ok").or_else(|| inp.get("confirm_result"));
    let ok = match ok { Some(v) => truthy(Some(v)), None => true };
    let calls = vec![json!({"call": "answer"}),
        json!({"call": "confirm_pending", "host": host, "port": port,
               "force": changed})];
    if !ok {
        let pending_v = pending.map(|p| Value::Object(p.clone()))
            .unwrap_or_else(|| json!({}));
        return ret("hostkey_callback",
            format!("❌ 主机密钥确认失败 {}:{}", host, port),
            vec![back_row()], calls, vec![],
            vec![("handled", json!(false)), ("pending", pending_v)]);
    }
    ret("hostkey_callback", format!("✅ 已信任 {}:{}", host, port),
        vec![back_row()], calls, vec![],
        vec![("handled", json!(true)), ("pending", json!({})),
             ("cleared", json!(["hk_pending"])),
             ("changed", json!(changed))])
}
fn handle_command_text(inp: &Obj) -> Value {
    let pending = d(inp.get("pending")).cloned().unwrap_or_default();
    let hk_in_pending = pending.get("hk_pending");
    if truthy(hk_in_pending) || truthy(inp.get("hk_pending")) {
        let hk = d(hk_in_pending)
            .or_else(|| d(inp.get("hk_pending")));
        let text = match hk {
            Some(h) if !h.is_empty() => {
                let mut merged = inp.clone();
                for (k, v) in h { merged.insert(k.clone(), v.clone()); }
                let (host, port) = host_port(h, None);
                pending_text(&host, port,
                    &or_s(&[h.get("fingerprint")], ""),
                    &or_s(&[h.get("key_type")], ""),
                    &or_s(&[h.get("expected")], ""),
                    truthy(h.get("changed")), &merged).0
            }
            _ => or_s(&[inp.get("pending_text")], ""),
        };
        return ret("handle_command_text", text, hk_kb(), vec![], vec![],
            vec![("handled", json!(false)),
                 ("pending", Value::Object(pending)),
                 ("resent", json!(true))]);
    }
    let text_in = match inp.get("text") {
        Some(v) if !matches!(v, Value::Null) => s(Some(v)),
        _ => String::new(),
    };
    let cmd = text_in.trim().to_string();
    if cmd.is_empty() {
        return ret("handle_command_text", String::new(), vec![], vec![],
            vec![], vec![("handled", json!(false)),
                         ("silent", json!(true))]);
    }
    let hosts: Vec<Value> = match inp.get("hosts") {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    };
    let idx_raw = inp.get("idx").or_else(|| pending.get("cmd_host_idx"));
    let idx = match idx_raw {
        Some(Value::Number(n)) => n.as_i64()
            .or_else(|| n.as_f64().map(|f| f as i64)),
        Some(v) => parse_idx(&s(Some(v))),
        None => None,
    };
    let norm = match py_norm(hosts.len(), idx) {
        Some(n) => n,
        None => return ret("handle_command_text",
            "主机不存在或列表已过期。".into(), vec![back_row()], vec![],
            vec![], vec![("handled", json!(false)),
                         ("cleared", json!(CLEAR_KEYS.to_vec())),
                         ("pending", json!({}))]),
    };
    let host = d(Some(&hosts[norm]));
    let name = host_name(host, norm);
    let (addr, port) = host_port(&Obj::new(), host);
    let user_id = or_s(&[inp.get("user_id")], "");
    let audit_user = if user_id.is_empty() { "root" } else { &user_id };
    if let Some(dangerous) = find_dangerous(&cmd) {
        let log = format!("⛔ blocked {}@{}: {}", audit_user, addr,
                          redact(&cmd));
        return ret("handle_command_text",
            format!("⛔ 危险命令已拦截（{}）：{}", dangerous, cmd),
            vec![json!([btn("✅ 完成".into(), "cmd:done".into())])],
            vec![], vec![json!(log)],
            vec![("handled", json!(false)),
                 ("dangerous", json!(dangerous)),
                 ("blocked", json!(true))]);
    }
    let audit_log = format!("▶️ exec {}@{}: {}", audit_user, addr,
                            redact(&cmd));
    let result = d(inp.get("result")).cloned().unwrap_or_default();
    let stage = or_s(&[inp.get("error_stage"),
                       result.get("error_stage")], "");
    let timeout_f = num(inp.get("timeout"))
        .filter(|f| *f != 0.0).unwrap_or(COMMAND_TIMEOUT as f64);
    let timeout = int_or_float(timeout_f);
    let calls = vec![json!({"call": "run_remote_command", "host": addr,
        "port": port, "command": cmd, "timeout": timeout})];
    let initial = format!("⏳ 正在 {} 执行：{}", name, cmd);
    let kb_done = vec![json!([btn("✅ 完成".into(), "cmd:done".into())])];
    if stage == "timeout" {
        return ret("handle_command_text",
            format!("⏰ 命令执行超时（{} 秒）：{}", s(Some(&timeout)), cmd),
            kb_done, calls, vec![json!(audit_log)],
            vec![("handled", json!(false)),
                 ("error_stage", json!("timeout")),
                 ("initial_text", json!(initial))]);
    }
    if stage == "unknown" || stage == "changed" {
        let fp = or_s(&[result.get("fingerprint"),
                        inp.get("fingerprint")], "");
        let kt = or_s(&[result.get("key_type")], "");
        let expected = or_s(&[result.get("expected")], "");
        let changed = stage == "changed";
        let mut merged = inp.clone();
        for (k, v) in &result { merged.insert(k.clone(), v.clone()); }
        let (text, kind) = pending_text(&addr, port, &fp, &kt, &expected,
                                        changed, &merged);
        let hk = json!({"host": addr, "port": port, "fingerprint": fp,
            "key_type": kt,
            "expected": if expected.is_empty() { Value::Null }
                        else { json!(expected) },
            "changed": changed});
        let mut new_pending = pending.clone();
        new_pending.insert("hk_pending".into(), hk);
        new_pending.insert("cmd_host_idx".into(), json!(norm));
        return ret("handle_command_text", text, hk_kb(), calls,
            vec![json!(audit_log)],
            vec![("handled", json!(false)), ("error_stage", json!(stage)),
                 ("kind", json!(kind)),
                 ("pending", Value::Object(new_pending)),
                 ("initial_text", json!(initial))]);
    }
    if ["remote", "auth", "ssh", "other"].contains(&stage.as_str()) {
        return ret("handle_command_text",
            format!("❌ 执行失败：{}",
                or_s(&[result.get("error_text"), inp.get("error_text"),
                       result.get("error")], &stage)),
            kb_done, calls, vec![json!(audit_log)],
            vec![("handled", json!(false)), ("error_stage", json!(stage)),
                 ("initial_text", json!(initial))]);
    }
    let stdout = if result.get("stdout").is_some() {
        decode_output(result.get("stdout"))
    } else { String::new() };
    let stderr = if result.get("stderr").is_some() {
        decode_output(result.get("stderr"))
    } else { String::new() };
    let mut output = if result.get("output").is_some() {
        decode_output(result.get("output"))
    } else { String::new() };
    if output.is_empty() {
        output = format!("{}{}{}", stdout,
            if !stdout.is_empty() && !stderr.is_empty() { "\n" } else { "" },
            stderr);
    }
    let exit_status = result.get("exit_status")
        .or_else(|| inp.get("exit_status")).cloned().unwrap_or(json!(0));
    let body = if output.is_empty() { "（无输出）" } else { &output };
    let full = format!("🖥️ {}（{}:{}）\n$ {}\n退出码：{}\n{}",
                       name, addr, port, cmd, s(Some(&exit_status)), body);
    let (chunks, truncated) = chunk_text(&full, CHUNK_SIZE, MAX_TOTAL);
    ret("handle_command_text", full, kb_done, calls,
        vec![json!(audit_log)],
        vec![("handled", json!(true)), ("exit_status", exit_status),
             ("output", json!(output)), ("chunks", json!(chunks)),
             ("truncated", json!(truncated)),
             ("initial_text", json!(initial)), ("index", json!(norm))])
}

fn dispatch(op: &str, inp: &Obj) -> Option<Value> {
    Some(match op {
        "fallback_unknown_text" => fallback_unknown_text(inp),
        "fallback_changed_text" => fallback_changed_text(inp),
        "fallback_fingerprint" => fallback_fingerprint(inp),
        "fallback_record_pending" => fallback_record_pending(inp),
        "fallback_match" => fallback_match(inp),
        "fallback_expected" => fallback_expected(inp),
        "fallback_write_known" => fallback_write_known(inp),
        "fallback_policy" => fallback_policy(inp),
        "fallback_classify" => fallback_classify(inp),
        "fallback_confirm_pending" => fallback_confirm_pending(inp),
        "fallback_list_pending" => fallback_list_pending(inp),
        "handlers_client_constants" => handlers_client_constants(inp),
        "client_reply_helpers" => client_reply_helpers(inp),
        "load_hosts" => load_hosts(inp),
        "find_dangerous_command" => find_dangerous_command(inp),
        "audit_command" => audit_command(inp),
        "chunk_output" => chunk_output(inp),
        "hostkey_pending_error" => hostkey_pending_error(inp),
        "host_key_pending_text" => host_key_pending_text(inp),
        "host_key_confirm_keyboard" => host_key_confirm_keyboard(inp),
        "new_ssh_client" => new_ssh_client(inp),
        "connect_host" => connect_host(inp),
        "put_remote_file" => put_remote_file(inp),
        "run_remote_command" => run_remote_command(inp),
        "host_select_keyboard" => host_select_keyboard(inp),
        "command_command" => command_command(inp),
        "command_host_callback" => command_host_callback(inp),
        "hostkey_callback" => hostkey_callback(inp),
        "handle_command_text" => handle_command_text(inp),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = io::stdin().take(1_048_577).read_to_string(&mut raw);
    if raw.len() > 1024 * 1024 {
        println!("{}", json!({"ok": false, "error": {"code": "bad_input",
            "message": "input too large"}}));
        std::process::exit(1);
    }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let req = match parsed {
        Ok(v) => v,
        Err(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_json",
                "message": "invalid json"}}));
            std::process::exit(1);
        }
    };
    let obj = match req.as_object() {
        Some(o) => o.clone(),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "request must be object"}}));
            std::process::exit(1);
        }
    };
    if obj.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        println!("{}", json!({"ok": false, "error": {"code": "bad_schema_version",
            "message": "schema_version must be 1"}}));
        std::process::exit(1);
    }
    let op = obj.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let empty = Map::new();
    let inp = match obj.get("input") {
        Some(Value::Object(o)) => o,
        Some(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "input must be object"}}));
            std::process::exit(1);
        }
        None => &empty,
    };
    match dispatch(op, inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "unknown_op",
                "message": "unknown op"}}));
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn inp(v: Value) -> Obj { v.as_object().unwrap().clone() }
    #[test]
    fn fingerprint_known_vector() {
        // SHA256("") base64 without padding
        let r = fallback_fingerprint(&inp(json!({"raw": ""})));
        assert_eq!(r["sha256"],
            json!("SHA256:47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU"));
        assert_eq!(r["md5"],
            json!("d4:1d:8c:d9:8f:00:b2:04:e9:80:09:98:ec:f8:42:7e"));
    }
    #[test]
    fn dangerous_and_redact() {
        assert_eq!(find_dangerous("rm -rf /"), Some("rm_rf_root"));
        assert_eq!(find_dangerous("ls -la"), None);
        assert_eq!(redact("login password=hunter2 ok"),
                   "login password=*** ok");
    }
    #[test]
    fn match_strips_padding() {
        assert!(fp_match(Some(&json!("abc=")), Some(&json!("abc"))));
        assert!(!fp_match(Some(&json!("")), Some(&json!("abc"))));
    }
    #[test]
    fn chunk_empty_and_truncate() {
        let (c, t) = chunk_text("", 4000, 20000);
        assert_eq!(c, vec![String::new()]);
        assert!(!t);
        let (c, t) = chunk_text(&"x".repeat(50), 10, 20);
        assert!(t);
        assert!(c.concat().contains("已截断"));
    }
}
