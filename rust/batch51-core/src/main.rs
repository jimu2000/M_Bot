//! batch51 pure-logic core: web/auth + auth_store uncovered (VERSION 3.42).
//! Python-spec mirror (batch51_pure_spec.py). Shadow pool: not deployed,
//! not hooked into execution. stdin/stdout JSON only; no network, file,
//! environment or system-time access. SHA256/HMAC/PBKDF2 hand-written.
use serde_json::{json, Value};
use std::io::Read;

const ITERATIONS: i64 = 600000;
const PREFIX: &str = "pbkdf2_sha256";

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
fn s_of(v: &Value) -> &str {
    v.as_str().unwrap_or("")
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
                    format!("{}", f)
                }
            }
        }
        other => other.to_string(),
    }
}
/// Python int() approximation (see SPEC.md).
fn int_like(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Some(i)
            } else if let Some(u) = n.as_u64() {
                i64::try_from(u).ok()
            } else {
                let f = n.as_f64()?;
                if f.is_nan() || f.is_infinite() {
                    None
                } else {
                    Some(f as i64)
                }
            }
        }
        Value::String(s) => {
            let t: String = s.trim().chars().filter(|c| *c != '_').collect();
            if t.is_empty() {
                return None;
            }
            let (sign, digits) = match t.strip_prefix('-') {
                Some(rest) => (-1i64, rest),
                None => (1i64, t.strip_prefix('+').unwrap_or(&t)),
            };
            if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
                return None;
            }
            digits.parse::<i64>().ok().map(|n| sign * n)
        }
        _ => None,
    }
}
/// Python float() approximation for JSON values.
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        Value::String(s) => s.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn num_or(v: &Value, default: f64) -> f64 {
    num(v).unwrap_or(default)
}
fn hex_bytes(v: &Value) -> Option<Vec<u8>> {
    let s = v.as_str()?;
    let cleaned: String = s.chars().filter(|c| *c != ' ').collect();
    if cleaned.len() % 2 != 0 {
        return None;
    }
    let mut out = Vec::with_capacity(cleaned.len() / 2);
    let bytes = cleaned.as_bytes();
    for pair in bytes.chunks(2) {
        let hi = (pair[0] as char).to_digit(16)?;
        let lo = (pair[1] as char).to_digit(16)?;
        out.push((hi * 16 + lo) as u8);
    }
    Some(out)
}
fn to_hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

// --- SHA256 / HMAC / PBKDF2 (hand-written, no extra dependency) ----------

const K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

fn sha256(data: &[u8]) -> [u8; 32] {
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
        0x1f83d9ab, 0x5be0cd19,
    ];
    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());
    for chunk in msg.chunks(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18)
                ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19)
                ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ (!e & g);
            let t1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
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
        for (slot, val) in h.iter_mut().zip([a, b, c, d, e, f, g, hh]) {
            *slot = slot.wrapping_add(val);
        }
    }
    let mut out = [0u8; 32];
    for (i, word) in h.iter().enumerate() {
        out[i * 4..i * 4 + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

fn hmac_sha256(key: &[u8], data: &[u8]) -> [u8; 32] {
    let mut key_block = [0u8; 64];
    if key.len() > 64 {
        key_block[..32].copy_from_slice(&sha256(key));
    } else {
        key_block[..key.len()].copy_from_slice(key);
    }
    let mut inner: Vec<u8> = key_block.iter().map(|b| b ^ 0x36).collect();
    inner.extend_from_slice(data);
    let inner_hash = sha256(&inner);
    let mut outer: Vec<u8> = key_block.iter().map(|b| b ^ 0x5c).collect();
    outer.extend_from_slice(&inner_hash);
    sha256(&outer)
}

/// PBKDF2-HMAC-SHA256, dklen 32 (single block), iterations >= 1.
fn pbkdf2_sha256(password: &[u8], salt: &[u8], iterations: i64) -> [u8; 32] {
    let mut first = salt.to_vec();
    first.extend_from_slice(&1u32.to_be_bytes());
    let mut u = hmac_sha256(password, &first);
    let mut out = u;
    for _ in 1..iterations.max(1) {
        u = hmac_sha256(password, &u);
        for i in 0..32 {
            out[i] ^= u[i];
        }
    }
    out
}

// --- ops -----------------------------------------------------------------

fn hash_format(i: &Value) -> Value {
    let iterations = get(i, "iterations");
    let mut it = if iterations.is_null() {
        ITERATIONS
    } else {
        int_like(iterations).unwrap_or(ITERATIONS)
    };
    if it < 1 {
        it = 1;
    }
    let salt = hex_bytes(get(i, "salt_hex")).unwrap_or_default();
    let digest = pbkdf2_sha256(s_of(get(i, "password")).as_bytes(), &salt, it);
    json!(format!(
        "{}${}${}${}",
        PREFIX,
        it,
        s_of(get(i, "salt_hex")),
        to_hex(&digest)
    ))
}

fn parse_stored(stored: &Value) -> Option<Vec<String>> {
    if !truthy(stored) {
        return None;
    }
    let s = stored.as_str()?;
    let parts: Vec<String> = s.split('$').map(|p| p.to_string()).collect();
    if parts.len() != 4 || parts[0] != PREFIX {
        return None;
    }
    Some(parts)
}

fn hash_iterations(stored: &Value) -> Option<i64> {
    let parts = parse_stored(stored)?;
    int_like(&json!(parts[1]))
}

fn verify_password(i: &Value) -> Value {
    let password = get(i, "password");
    let stored = get(i, "stored");
    if !truthy(password) || !truthy(stored) {
        return json!(false);
    }
    let parts = match parse_stored(stored) {
        Some(p) => p,
        None => return json!(false),
    };
    let it = int_like(&json!(parts[1]));
    let salt = hex_bytes(&json!(parts[2]));
    let expected = hex_bytes(&json!(parts[3]));
    let (it, salt) = match (it, salt, expected) {
        (Some(it), Some(salt), Some(_)) if it >= 1 => (it, salt),
        _ => return json!(false),
    };
    let digest = pbkdf2_sha256(s_of(password).as_bytes(), &salt, it);
    let digest_hex = to_hex(&digest);
    // constant-time compare of the hex forms (case-sensitive)
    let (a, b) = (digest_hex.as_bytes(), parts[3].as_bytes());
    let mut diff = (a.len() ^ b.len()) as u8;
    for idx in 0..a.len().min(b.len()) {
        diff |= a[idx] ^ b[idx];
    }
    json!(diff == 0)
}

fn purge_cap(i: &Value) -> Value {
    let now = num_or(get(i, "now"), 0.0);
    let cap = if get(i, "max_stored").is_null() {
        1000
    } else {
        int_like(get(i, "max_stored")).unwrap_or(1000)
    };
    let empty: Vec<Value> = Vec::new();
    let recs: Vec<&Value> = match get(i, "records").as_array() {
        Some(a) => a.iter().filter(|r| r.is_object()).collect(),
        None => empty.iter().collect(),
    };
    let expires = |r: &Value| num_or(get(r, "expires"), 0.0);
    let mut deleted: Vec<Value> = recs
        .iter()
        .filter(|r| expires(r) <= now)
        .map(|r| get(r, "id").clone())
        .collect();
    let keep: Vec<&Value> = recs
        .iter()
        .filter(|r| expires(r) > now)
        .copied()
        .collect();
    let mut keep_ids: Vec<Value> =
        keep.iter().map(|r| get(r, "id").clone()).collect();
    if (keep.len() as i64) >= cap {
        let excess = keep.len() as i64 - cap + 1;
        if excess > 0 {
            let mut order: Vec<usize> = (0..keep.len()).collect();
            order.sort_by(|&a, &b| {
                expires(keep[a])
                    .partial_cmp(&expires(keep[b]))
                    .unwrap_or(std::cmp::Ordering::Equal)
            });
            let drop: Vec<usize> =
                order.iter().take(excess as usize).copied().collect();
            for &idx in &drop {
                deleted.push(get(keep[idx], "id").clone());
            }
            keep_ids = keep
                .iter()
                .enumerate()
                .filter(|(idx, _)| !drop.contains(idx))
                .map(|(_, r)| get(r, "id").clone())
                .collect();
        }
    }
    json!([keep_ids, deleted])
}

fn can_send(last: &Value, cooldown: &Value, now: &Value) -> (bool, i64) {
    if last.is_null() {
        return (true, 0);
    }
    let cd = if cooldown.is_null() {
        60.0
    } else {
        num_or(cooldown, 60.0)
    };
    let remaining = (cd - (num_or(now, 0.0) - num_or(last, 0.0))) as i64;
    if remaining <= 0 {
        (true, 0)
    } else {
        (false, remaining)
    }
}

fn code_create(i: &Value) -> Value {
    let code = get(i, "code");
    let code = if code.is_null() {
        let rv = int_like(get(i, "random_value")).unwrap_or(0);
        format!("{:06}", 100000 + rv.rem_euclid(900000))
    } else {
        py_str(code)
    };
    let expire = if get(i, "expire").is_null() {
        300.0
    } else {
        num_or(get(i, "expire"), 300.0)
    };
    let expires = num_or(get(i, "now"), 0.0) + expire;
    let expires = if expires == expires.trunc() && expires.abs() < 9e15 {
        json!(expires as i64)
    } else {
        json!(expires)
    };
    json!({"code_id": get(i, "code_id"), "code": code,
           "expires": expires, "failures": 0})
}

fn code_verify(i: &Value) -> Value {
    let record = get(i, "record");
    if !truthy(get(i, "code_id")) || !truthy(get(i, "code")) {
        return json!([false, "none", record]);
    }
    if !record.is_object() || !truthy(record) {
        return json!([false, "none", record]);
    }
    if num_or(get(record, "expires"), 0.0) <= num_or(get(i, "now"), 0.0) {
        return json!([false, "delete", null]);
    }
    if get(record, "code") == &json!(py_str(get(i, "code")).trim()) {
        return json!([true, "delete", null]);
    }
    let failures = int_like(get(record, "failures")).unwrap_or(0) + 1;
    if failures >= 5 {
        return json!([false, "delete", null]);
    }
    let mut updated = record.clone();
    updated["failures"] = json!(failures);
    json!([false, "update", updated])
}

fn windows(now: &Value) -> (f64, i64, i64) {
    let n = num_or(now, 0.0);
    (n, (n / 3600.0).floor() as i64, (n / 86400.0).floor() as i64)
}

fn row_counts(row: &Value, hour: i64, day: i64) -> (i64, i64) {
    let count = |window_key: &str, count_key: &str, window: i64| -> i64 {
        if !row.is_object() || int_like(get(row, window_key)) != Some(window) {
            return 0;
        }
        int_like(get(row, count_key)).unwrap_or(0)
    };
    (
        count("hour_window", "hour_count", hour),
        count("day_window", "day_count", day),
    )
}

fn send_limit(row: &Value, now: &Value) -> (bool, i64, &'static str) {
    let (n, hour, day) = windows(now);
    let (hour_count, day_count) = row_counts(row, hour, day);
    if hour_count >= 10 {
        let retry = (((hour + 1) as f64 * 3600.0 - n) as i64 + 1).max(1);
        return (false, retry, "hourly");
    }
    if day_count >= 30 {
        let retry = (((day + 1) as f64 * 86400.0 - n) as i64 + 1).max(1);
        return (false, retry, "daily");
    }
    (true, 0, "")
}

fn record_send(row: &Value, now: &Value) -> Value {
    let (_, hour, day) = windows(now);
    let (hour_count, day_count) = row_counts(row, hour, day);
    json!({"hour_window": hour, "hour_count": hour_count + 1,
           "day_window": day, "day_count": day_count + 1})
}

fn is_memory_path(path: &Value) -> bool {
    let p = s_of(path);
    p == ":memory:" || (p.starts_with("file:") && p.contains("mode=memory"))
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    let result = match op {
        "hash_format" => hash_format(i),
        "hash_iterations" => match hash_iterations(get(i, "stored")) {
            Some(n) => json!(n),
            None => Value::Null,
        },
        "needs_rehash" => match hash_iterations(get(i, "stored")) {
            Some(n) => json!(n < ITERATIONS),
            None => json!(false),
        },
        "verify_password" => verify_password(i),
        "password_version" => {
            json!(int_like(get(i, "row_value")).unwrap_or(0))
        }
        "purge_cap" => purge_cap(i),
        "can_send" => {
            let (ok, remaining) =
                can_send(get(i, "last_sent"), get(i, "cooldown"),
                         get(i, "now"));
            json!([ok, remaining])
        }
        "code_create" => code_create(i),
        "code_verify" => code_verify(i),
        "send_limit" => {
            let (ok, retry, reason) = send_limit(get(i, "row"), get(i, "now"));
            json!([ok, retry, reason])
        }
        "record_send" => record_send(get(i, "row"), get(i, "now")),
        "reserve_send" => {
            let (ok, remaining) =
                can_send(get(i, "last_sent"), get(i, "cooldown"),
                         get(i, "now"));
            if !ok {
                json!([false, remaining, "cooldown", get(i, "last_sent"),
                       get(i, "row")])
            } else {
                let (ok, retry, reason) =
                    send_limit(get(i, "row"), get(i, "now"));
                if !ok {
                    json!([false, retry, reason, get(i, "last_sent"),
                           get(i, "row")])
                } else {
                    json!([true, 0, "", get(i, "now"),
                           record_send(get(i, "row"), get(i, "now"))])
                }
            }
        }
        "release_send" => {
            let row = get(i, "row");
            if !row.is_object() {
                json!([null, null])
            } else {
                let (_, hour, day) = windows(get(i, "now"));
                let (hour_count, day_count) = row_counts(row, hour, day);
                json!([null, {"hour_window": hour,
                              "hour_count": (hour_count - 1).max(0),
                              "day_window": day,
                              "day_count": (day_count - 1).max(0)}])
            }
        }
        "magic_consume" => {
            if !truthy(get(i, "token")) {
                json!([false, false])
            } else {
                let ok = num(get(i, "expires"))
                    .map(|e| e > num_or(get(i, "now"), 0.0))
                    .unwrap_or(false);
                json!([ok, true])
            }
        }
        "reauth_hash" => {
            let token = get(i, "token");
            let text = if truthy(token) { py_str(token) } else { String::new() };
            json!(to_hex(&sha256(text.as_bytes())))
        }
        "reauth_fresh" => {
            let token = get(i, "token");
            let at = get(i, "reauth_at");
            if !truthy(token) || at.is_null() {
                json!(false)
            } else {
                let limit = if get(i, "limit").is_null() {
                    600.0
                } else {
                    num_or(get(i, "limit"), 600.0)
                };
                match num(at) {
                    Some(at) => {
                        json!(num_or(get(i, "now"), 0.0) - at < limit)
                    }
                    None => json!(false),
                }
            }
        }
        "main_validate" => {
            let password = get(i, "password");
            if !truthy(password) {
                json!([false, 1, "密码不能为空。"])
            } else if password != get(i, "confirm") {
                json!([false, 1, "两次密码不一致，请重新运行。"])
            } else {
                json!([true, 0, [
                    "生成 Web 面板管理员密码哈希（哈希只显示一次，请妥善保存）",
                    "<hash>",
                    "把上面这行设为环境变量 MBOT_WEB_PASSWORD_HASH 后再启动面板，例如：",
                    "  export MBOT_WEB_PASSWORD_HASH='<上面那行>'",
                ]])
            }
        }
        "db_path_decision" => {
            let kind = get(i, "kind");
            if kind.is_null() || matches!(kind.as_str(), Some("none" | "memory"))
            {
                json!({"path": format!(
                           "file:mbot-auth-{}?mode=memory&cache=shared",
                           s_of(get(i, "uuid_hex"))),
                       "anchor": true, "busy_timeout": 5000})
            } else if matches!(kind.as_str(), Some("callable" | "str")) {
                json!({"path": get(i, "value"), "anchor": false,
                       "busy_timeout": 5000})
            } else {
                let base = s_of(get(i, "data_dir")).trim_end_matches('/');
                let path = if base.is_empty() {
                    "mbot_sessions.db".to_string()
                } else {
                    format!("{}/mbot_sessions.db", base)
                };
                json!({"path": path, "anchor": false, "busy_timeout": 5000})
            }
        }
        "is_memory_path" => json!(is_memory_path(get(i, "path"))),
        "schema_decision" => {
            let modes = get(i, "modes");
            let mut chmod: Vec<Value> = Vec::new();
            if !truthy(get(i, "is_memory")) {
                for name in ["file", "wal", "shm"] {
                    let entry = get(modes, name);
                    if !entry.is_object() || !truthy(get(entry, "exists")) {
                        continue;
                    }
                    let mode = int_like(get(entry, "mode")).unwrap_or(0);
                    if mode & 0o777 != 0o600 {
                        chmod.push(json!(name));
                    }
                }
            }
            let missing = |cols: &Value, name: &str| -> bool {
                if !truthy(cols) {
                    return false;
                }
                match cols {
                    Value::Array(a) => {
                        !a.iter().any(|c| c.as_str() == Some(name))
                    }
                    Value::String(s) => !s.contains(name),
                    _ => true,
                }
            };
            json!({
                "tables": ["sessions", "login_guard", "telegram_codes",
                           "telegram_cooldowns", "telegram_send_limits",
                           "magic_tokens", "captchas", "captcha_rate",
                           "reauth", "meta"],
                "alter_sessions_password_version":
                    missing(get(i, "session_cols"), "password_version"),
                "alter_telegram_failures":
                    missing(get(i, "telegram_cols"), "failures"),
                "chmod": chmod,
            })
        }
        "connect_decision" => {
            let memory = is_memory_path(get(i, "path"));
            json!({"uri": memory, "timeout": 5, "busy_timeout": 5000,
                   "wal": !memory,
                   "synchronous": if memory { Value::Null }
                                  else { json!("NORMAL") },
                   "create_schema": !truthy(get(i, "schema_done"))})
        }
        "transaction_decision" => json!({
            "begin": if truthy(get(i, "immediate")) {
                "BEGIN IMMEDIATE"
            } else {
                "BEGIN"
            },
            "finish": if truthy(get(i, "failed")) {
                "rollback"
            } else {
                "commit"
            },
            "close": true, "suppress": false,
        }),
        "auth_constants" => json!({
            "hash_algorithm": "sha256",
            "iterations": ITERATIONS,
            "salt_bytes": 16,
            "prefix": PREFIX,
            "telegram_expire": 300,
            "telegram_cooldown": 60,
            "telegram_max_failures": 5,
            "telegram_hourly_limit": 10,
            "telegram_daily_limit": 30,
            "magic_expire": 300,
            "telegram_max_stored": 1000,
            "magic_max_stored": 1000,
            "reauth_limit": 600,
            "db_filename": "mbot_sessions.db",
            "busy_timeout": 5000,
        }),
        _ => return None,
    };
    Some(result)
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
    fn sha256_known_vector() {
        assert_eq!(
            to_hex(&sha256(b"abc")),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }
    #[test]
    fn pbkdf2_roundtrip() {
        let stored = dispatch(
            "hash_format",
            &json!({"password": "fake-pass-1",
                    "salt_hex": "00112233445566778899aabbccddeeff",
                    "iterations": 1000}),
        )
        .unwrap();
        let ok = dispatch(
            "verify_password",
            &json!({"password": "fake-pass-1", "stored": stored}),
        )
        .unwrap();
        assert_eq!(ok, json!(true));
        let bad = dispatch(
            "verify_password",
            &json!({"password": "wrong", "stored": stored}),
        )
        .unwrap();
        assert_eq!(bad, json!(false));
    }
    #[test]
    fn code_verify_fifth_failure_deletes() {
        let r = dispatch(
            "code_verify",
            &json!({"record": {"code_id": "cid", "code": "223456",
                               "expires": 999999, "failures": 4},
                    "code_id": "cid", "code": "000000", "now": 1000}),
        )
        .unwrap();
        assert_eq!(r, json!([false, "delete", null]));
    }
    #[test]
    fn send_limit_hourly() {
        let r = dispatch(
            "send_limit",
            &json!({"row": {"hour_window": 25, "hour_count": 10,
                            "day_window": 1, "day_count": 10},
                    "now": 90000}),
        )
        .unwrap();
        assert_eq!(r[0], json!(false));
        assert_eq!(r[2], json!("hourly"));
    }
}
