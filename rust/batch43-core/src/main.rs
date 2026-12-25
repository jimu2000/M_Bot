//! batch43 pure logic: web/captcha (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Randomness/time are inputs.
use serde_json::{json, Map, Value};
use std::io::Read;

const CHARS: &str = "23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz";

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map_or(false, |x| x != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|m| m.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 { format!("{:.1}", f) }
                else { format!("{}", f) }
            }
        }
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, x)| format!("{}: {}",
                py_repr(&Value::String(k.clone())), py_repr(x)))
             .collect::<Vec<_>>().join(", ")),
    }
}
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => {
            let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
            let mut out = String::new();
            out.push(quote);
            for c in s.chars() {
                match c {
                    '\\' => out.push_str("\\\\"),
                    '\n' => out.push_str("\\n"),
                    '\r' => out.push_str("\\r"),
                    '\t' => out.push_str("\\t"),
                    c if c == quote => { out.push('\\'); out.push(c); }
                    c if (c as u32) < 0x20 || (c as u32) == 0x7f =>
                        out.push_str(&format!("\\x{:02x}", c as u32)),
                    c => out.push(c),
                }
            }
            out.push(quote);
            out
        }
        other => py_str(other),
    }
}
fn is_num(v: &Value) -> bool { v.is_number() }
fn num(v: &Value) -> f64 { v.as_f64().unwrap_or(0.0) }
fn int_like(v: &Value, default: i64) -> i64 {
    match v {
        Value::Bool(b) => *b as i64,
        Value::Number(n) => n.as_f64().map_or(default, |x| x as i64),
        _ => default,
    }
}
fn add_num(a: &Value, b: &Value) -> Value {
    // Python int+int stays int; otherwise float. Non-numeric counts as 0.
    let ai = if is_num(a) { a.as_i64() } else { Some(0) };
    let bi = if is_num(b) { b.as_i64() } else { Some(0) };
    if let (Some(x), Some(y)) = (ai, bi) {
        if let Some(s) = x.checked_add(y) { return json!(s); }
    }
    let x = if is_num(a) { num(a) } else { 0.0 };
    let y = if is_num(b) { num(b) } else { 0.0 };
    json!(x + y)
}
fn records(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}

fn answer_from_indices(indices: &Value, length: &Value) -> String {
    let arr = match indices.as_array() {
        Some(a) if !a.is_empty() => a,
        _ => return String::new(),
    };
    let n = if length.is_null() { arr.len() as i64 }
            else { int_like(length, arr.len() as i64) };
    if n <= 0 { return String::new(); }
    let chars: Vec<char> = CHARS.chars().collect();
    let mut out = String::new();
    for i in 0..n {
        let idx = int_like(&arr[(i as usize) % arr.len()], 0);
        out.push(chars[idx.rem_euclid(chars.len() as i64) as usize]);
    }
    out
}

fn captcha_svg(answer: &Value, randoms: &Value) -> Value {
    let text_answer = match answer {
        Value::String(s) => s.clone(),
        other => py_str(other),
    };
    let vals: Vec<Value> = randoms.as_array().cloned().unwrap_or_default();
    let mut pos = 0usize;
    let mut nxt = || {
        let v = vals.get(pos).cloned().unwrap_or(json!(0));
        pos += 1;
        v
    };
    let mut parts = String::from(
        "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"160\" \
         height=\"60\" viewBox=\"0 0 160 60\">\
         <rect width=\"160\" height=\"60\" fill=\"#ffffff\"/>");
    for _ in 0..3 {
        let (x1, y1, x2, y2) = (nxt(), nxt(), nxt(), nxt());
        parts.push_str(&format!(
            "<line x1=\"{}\" y1=\"{}\" x2=\"{}\" y2=\"{}\" \
             stroke=\"#cccccc\" stroke-width=\"1\"/>",
            py_str(&x1), py_str(&y1), py_str(&x2), py_str(&y2)));
    }
    let chars: Vec<char> = text_answer.chars().collect();
    let step = (160 - 28) / std::cmp::max(1, chars.len() as i64);
    for (i, ch) in chars.iter().enumerate() {
        let (r, g, b, y) = (nxt(), nxt(), nxt(), nxt());
        parts.push_str(&format!(
            "<text x=\"{}\" y=\"{}\" font-family=\"monospace\" \
             font-size=\"32\" font-weight=\"bold\" \
             fill=\"#{:02x}{:02x}{:02x}\">{}</text>",
            14 + i as i64 * step, py_str(&y),
            int_like(&r, 0).rem_euclid(256),
            int_like(&g, 0).rem_euclid(256),
            int_like(&b, 0).rem_euclid(256), ch));
    }
    parts.push_str("</svg>");
    json!({"text": parts, "mime": "image/svg+xml"})
}

fn expired_row(row: &Value, now: &Value) -> bool {
    let exp = field(row, "expires");
    row.is_object() && is_num(&exp) && is_num(now) && num(&exp) <= num(now)
}

fn cleanup_captchas(recs_in: &Value, now: &Value) -> (Map<String, Value>, usize) {
    let recs = records(recs_in);
    let total = recs.len();
    let kept: Map<String, Value> = recs.into_iter()
        .filter(|(_, v)| !expired_row(v, now)).collect();
    let removed = total - kept.len();
    (kept, removed)
}

fn create_decision(inp: &Value) -> Value {
    let now = field(inp, "now");
    let expire = field(inp, "expire_seconds");
    let expire = if expire.is_null() { json!(300) } else { expire };
    let limit = field(inp, "max_stored");
    let limit = if limit.is_null() { json!(1000) } else { limit };
    let (mut kept, _) = cleanup_captchas(&field(inp, "records"), &now);
    if is_num(&limit) && (kept.len() as f64) >= num(&limit) {
        return json!([false,
            format!("验证码存储已满（{} 条），请稍后再试", kept.len()),
            Value::Object(kept)]);
    }
    let new_id = field(inp, "new_id");
    let answer = field(inp, "answer");
    kept.insert(py_str(&new_id),
                json!({"answer": answer, "expires": add_num(&now, &expire)}));
    json!([true, new_id, answer, Value::Object(kept)])
}

fn verify_decision(inp: &Value) -> Value {
    let mut recs = records(&field(inp, "records"));
    let captcha_id = field(inp, "captcha_id");
    let answer = field(inp, "answer");
    let now = field(inp, "now");
    if !truthy(&captcha_id) || !truthy(&answer) {
        return json!([false, Value::Object(recs)]);
    }
    let row = recs.shift_remove(&py_str(&captcha_id));
    let row = match row {
        Some(r) if r.is_object() => r,
        _ => return json!([false, Value::Object(recs)]),
    };
    let exp = field(&row, "expires");
    if !is_num(&exp) || (is_num(&now) && num(&exp) <= num(&now)) {
        return json!([false, Value::Object(recs)]);
    }
    let expected = field(&row, "answer");
    let expected = match expected.as_str() {
        Some(s) => s.to_lowercase(),
        None => return json!([false, Value::Object(recs)]),
    };
    let given = py_str(&answer).to_lowercase();
    let a: Vec<char> = expected.chars().collect();
    let b: Vec<char> = given.chars().collect();
    let mut diff = (a.len() ^ b.len()) as u32;
    for i in 0..std::cmp::max(a.len(), b.len()) {
        diff |= (*a.get(i).unwrap_or(&'\0') as u32)
              ^ (*b.get(i).unwrap_or(&'\0') as u32);
    }
    json!([diff == 0, Value::Object(recs)])
}

fn cleanup_rate(recs_in: &Value, now: &Value, window: &Value)
    -> (Map<String, Value>, usize) {
    let win = if window.is_null() { json!(60) } else { window.clone() };
    let recs = records(recs_in);
    let total = recs.len();
    let kept: Map<String, Value> = recs.into_iter().filter(|(_, row)| {
        let ws = field(row, "window_start");
        !(row.is_object() && is_num(&ws) && is_num(now) && is_num(&win)
          && num(&ws) <= num(now) - num(&win))
    }).collect();
    let removed = total - kept.len();
    (kept, removed)
}

fn rate_decision(inp: &Value) -> Value {
    let now = field(inp, "now");
    let limit = field(inp, "limit");
    let limit = if limit.is_null() { json!(20) } else { limit };
    let window = field(inp, "window");
    let win = if window.is_null() { json!(60) } else { window };
    let key_v = field(inp, "key");
    let key = if truthy(&key_v) { py_str(&key_v) } else { String::new() };
    let (mut kept, _) = cleanup_rate(&field(inp, "records"), &now, &win);
    let row = kept.get(&key).cloned();
    let ws = row.as_ref().map(|r| field(r, "window_start"))
        .unwrap_or(Value::Null);
    let reset = match &row {
        Some(r) if r.is_object() && is_num(&ws) =>
            is_num(&now) && is_num(&win) && num(&now) - num(&ws) >= num(&win),
        _ => true,
    };
    if reset {
        kept.insert(key, json!({"window_start": now, "count": 1}));
        return json!([true, 0, Value::Object(kept)]);
    }
    let mut row = row.unwrap();
    let count = field(&row, "count");
    if is_num(&count) && is_num(&limit) && num(&count) >= num(&limit) {
        let retry = if is_num(&win) && is_num(&now) {
            (num(&win) - (num(&now) - num(&ws))) as i64
        } else { 0 };
        return json!([false, retry, Value::Object(kept)]);
    }
    if let Some(obj) = row.as_object_mut() {
        obj.insert("count".into(), add_num(&count, &json!(1)));
    }
    kept.insert(key, row);
    json!([true, 0, Value::Object(kept)])
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "answer_from_indices" => json!(answer_from_indices(
            &field(inp, "indices"), &field(inp, "length"))),
        "captcha_svg" => captcha_svg(&field(inp, "answer"),
                                     &field(inp, "randoms")),
        "create_decision" => create_decision(inp),
        "verify_decision" => verify_decision(inp),
        "rate_decision" => rate_decision(inp),
        "cleanup_captchas" => {
            let (kept, removed) = cleanup_captchas(
                &field(inp, "records"), &field(inp, "now"));
            json!([Value::Object(kept), removed])
        }
        "cleanup_rate" => {
            let (kept, removed) = cleanup_rate(
                &field(inp, "records"), &field(inp, "now"),
                &field(inp, "window"));
            json!([Value::Object(kept), removed])
        }
        "captcha_constants" => json!({
            "chars": CHARS, "length": 5, "expire_seconds": 300,
            "rate_limit": 20, "rate_window": 60, "max_stored": 1000,
            "width": 160, "height": 60}),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let (code, out) = match serde_json::from_str::<Value>(&raw) {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if field(&v, "schema_version") != json!(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = field(&v, "op");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match op.as_str().and_then(|o| dispatch(o, &input)) {
                        Some(r) => (0, json!({"ok": true, "result": r})),
                        None => (1, json!({"ok": false,
                                           "error": {"code": "unknown_op"}})),
                    }
                }
            }
        }
    };
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn answer_indices() {
        assert_eq!(CHARS.chars().count(), 55);
        assert_eq!(answer_from_indices(&json!([0, 1, 2, 3, 4]), &json!(null)),
                   "23456");
        assert_eq!(answer_from_indices(&json!([55, -1]), &json!(null)), "2z");
        assert_eq!(answer_from_indices(&json!([0]), &json!(5)), "22222");
        assert_eq!(answer_from_indices(&json!([]), &json!(5)), "");
    }

    #[test]
    fn svg_structure() {
        let r = captcha_svg(&json!("Ab3"),
            &json!([0, 1, 160, 60, 10, 20, 30, 40, 255, 0, 16, 35,
                    1, 2, 3, 36, 0, 0, 0, 0,
                    300, -1, 128, 41]));
        let text = r["text"].as_str().unwrap();
        assert_eq!(r["mime"], json!("image/svg+xml"));
        assert!(text.starts_with("<svg xmlns="));
        assert!(text.contains("stroke=\"#cccccc\""));
        assert!(text.contains("fill=\"#2cff80\""));  // 300%256, -1%256, 128
        assert!(text.contains(">A</text>"));
        assert!(text.ends_with("</svg>"));
    }

    #[test]
    fn create_verify() {
        let created = create_decision(&json!({
            "records": {"old": {"answer": "x", "expires": 100}},
            "now": 100, "expire_seconds": null, "max_stored": null,
            "new_id": "id1", "answer": "AbC"}));
        assert_eq!(created[0], json!(true));
        assert_eq!(created[3]["id1"]["expires"], json!(400));
        assert!(created[3].get("old").is_none());  // expires<=now deleted
        let recs = created[3].clone();
        let ok = verify_decision(&json!({"records": recs, "captcha_id": "id1",
            "answer": "abc", "now": 200}));
        assert_eq!(ok[0], json!(true));
        assert_eq!(ok[1], json!({}));  // deleted regardless
        let full = create_decision(&json!({
            "records": {"a": {"answer": "x", "expires": 999}},
            "now": 100, "expire_seconds": 300, "max_stored": 1,
            "new_id": "b", "answer": "y"}));
        assert_eq!(full[0], json!(false));
        assert_eq!(full[1], json!("验证码存储已满（1 条），请稍后再试"));
    }

    #[test]
    fn rate_and_cleanup() {
        let r = rate_decision(&json!({"records": {}, "key": "203.0.113.7",
            "now": 1000, "limit": null, "window": null}));
        assert_eq!(r[0], json!(true));
        assert_eq!(r[2]["203.0.113.7"]["count"], json!(1));
        let limited = rate_decision(&json!({
            "records": {"k": {"window_start": 1000, "count": 20}},
            "key": "k", "now": 1030, "limit": 20, "window": 60}));
        assert_eq!(limited[0], json!(false));
        assert_eq!(limited[1], json!(30));
        // Boundary: window_start == now-window cleaned, then reset.
        let boundary = rate_decision(&json!({
            "records": {"k": {"window_start": 940, "count": 20}},
            "key": "k", "now": 1000, "limit": 20, "window": 60}));
        assert_eq!(boundary[0], json!(true));
        assert_eq!(boundary[2]["k"]["count"], json!(1));
        let (kept, removed) = cleanup_captchas(
            &json!({"a": {"answer": "x", "expires": 100},
                    "b": {"answer": "y", "expires": 101}}), &json!(100));
        assert_eq!(removed, 1);
        assert!(kept.contains_key("b"));
    }
}
