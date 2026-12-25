//! M.Bot batch5 pure logic core (keyboards/bark), Python-spec mirror.
//! stdin: {"schema_version":1,"op":"...","input":{...}}
//! stdout: {"schema_version":1,"ok":true,"result":...} or error envelope.
use serde_json::{json, Map, Value};
use std::io::Read;

const MENU_PAGE_SIZE: usize = 22;
const MENU_KEYS: [&str; 54] = [
    "boot", "ip", "resume", "ipv6", "resize", "instances", "volumes",
    "users", "monitor", "autostart", "openport", "workflows", "clients",
    "health", "autoip", "presets", "subscription", "traffic", "quota",
    "tasks", "load", "memballoon", "memclear", "cost", "mfa", "disable",
    "delapi", "daily", "emails", "restart", "upgrade", "regions", "logs",
    "batch", "a1health", "traffic_guard", "keepalive", "sslwatch",
    "objectstorage", "email", "plans", "bark", "rescue", "oracleping",
    "cfip", "monthly_cost", "firewall", "a1audit", "emaildomains", "tftp",
    "cost_guard", "inbox", "security_guard", "domains",
];

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// Python str() approximation for scalars; None for array/object.
fn py_str(v: &Value) -> Option<String> {
    match v {
        Value::Null => Some(String::new()),
        Value::Bool(b) => Some(if *b { "True".into() } else { "False".into() }),
        Value::Number(n) => Some(n.to_string()),
        Value::String(s) => Some(s.clone()),
        _ => None,
    }
}

fn get<'a>(obj: &'a Map<String, Value>, key: &str) -> Value {
    obj.get(key).cloned().unwrap_or(Value::Null)
}

fn last_chars(s: &str, n: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    let start = chars.len().saturating_sub(n);
    chars[start..].iter().collect()
}

fn menu_page(page: &Value) -> Value {
    let mut p: i64 = match page {
        Value::Number(n) => n.as_i64().unwrap_or_else(|| n.as_f64().map(|f| f as i64).unwrap_or(0)),
        Value::Bool(b) => *b as i64,
        Value::String(s) => s.trim().parse::<i64>().unwrap_or(0),
        _ => 0,
    };
    let total = (MENU_KEYS.len() + MENU_PAGE_SIZE - 1) / MENU_PAGE_SIZE;
    p = p.max(0).min(total as i64 - 1);
    let start = p as usize * MENU_PAGE_SIZE;
    let end = (start + MENU_PAGE_SIZE).min(MENU_KEYS.len());
    json!({"keys": MENU_KEYS[start..end].to_vec(), "page": p, "total_pages": total})
}

fn short_shape(shape: &Value) -> Result<String, String> {
    if !truthy(shape) {
        return Ok("?".into());
    }
    let text = py_str(shape).ok_or("bad_input")?.replace("VM.Standard.", "");
    if text.is_empty() {
        return Ok("?".into());
    }
    Ok(text.split('.').next().unwrap_or("").to_string())
}

fn instance_button_text(inst: &Value) -> Result<String, String> {
    let empty = Map::new();
    let obj = inst.as_object().unwrap_or(&empty);
    let dn = get(obj, "display-name");
    let name = if truthy(&dn) {
        py_str(&dn).ok_or("bad_input")?
    } else {
        last_chars(&py_str(&get(obj, "id")).ok_or("bad_input")?, 4)
    };
    let shape = short_shape(&get(obj, "shape"))?;
    let ip = get(obj, "public-ip");
    if truthy(&ip) {
        let ip = py_str(&ip).ok_or("bad_input")?;
        return Ok(format!("{name} · {shape} · {ip}"));
    }
    let state = py_str(&get(obj, "state")).ok_or("bad_input")?.to_uppercase();
    let word = match state.as_str() {
        "RUNNING" => "运行中".to_string(),
        "STOPPED" => "已停止".to_string(),
        "TERMINATED" => "已终止".to_string(),
        "" => "?".to_string(),
        other => other.to_string(),
    };
    Ok(format!("{name} · {shape} · {word}"))
}

/// Hand-rolled urllib.parse.urlparse equivalent for scheme/netloc/path.
fn parse_url(url: &str) -> Option<(String, String, String)> {
    // urlparse raises ValueError on unmatched '[' in netloc-ish input.
    let mut scheme = String::new();
    let mut rest = url;
    if let Some(colon) = url.find(':') {
        let cand = &url[..colon];
        let valid = !cand.is_empty()
            && cand.chars().next().map(|c| c.is_ascii_alphabetic()).unwrap_or(false)
            && cand.chars().all(|c| c.is_ascii_alphanumeric() || "+-.".contains(c));
        // scheme only if colon precedes any '/', '?', '#'
        let first_sep = url.find(['/', '?', '#']).unwrap_or(usize::MAX);
        if valid && colon < first_sep {
            scheme = cand.to_ascii_lowercase();
            rest = &url[colon + 1..];
        }
    }
    let (netloc, path) = if let Some(after) = rest.strip_prefix("//") {
        let end = after.find(['/', '?', '#']).unwrap_or(after.len());
        let netloc = &after[..end];
        if netloc.contains('[') && !netloc.contains(']') {
            return None;
        }
        (netloc.to_string(), after[end..].to_string())
    } else {
        (String::new(), rest.to_string())
    };
    let path_end = path.find(['?', '#']).unwrap_or(path.len());
    Some((scheme, netloc, path[..path_end].to_string()))
}

fn mask_bark_url(url: &Value) -> Result<String, String> {
    if !truthy(url) {
        return Ok("未设置".into());
    }
    let text = py_str(url).ok_or("bad_input")?;
    let (scheme, netloc, path) = match parse_url(&text) {
        Some(t) => t,
        None => return Ok("…".into()),
    };
    let host = if !netloc.is_empty() {
        netloc
    } else {
        path.trim_matches('/').split('/').next().unwrap_or("").to_string()
    };
    let seg = path.trim_end_matches('/').rsplit('/').next().unwrap_or("");
    let tail = last_chars(seg, 4);
    if !tail.is_empty() {
        Ok(format!("{scheme}://{host}/…{tail}"))
    } else {
        Ok(format!("{scheme}://{host}/…"))
    }
}

fn bark_configured(cfg: &Value) -> bool {
    let Some(obj) = cfg.as_object() else { return false };
    let key_ok = matches!(obj.get("key"), Some(Value::String(s)) if s.chars().count() == 32);
    truthy(&get(obj, "url")) && key_ok
}

fn dispatch(op: &str, input: &Map<String, Value>) -> Result<Value, String> {
    match op {
        "menu_page" => Ok(menu_page(&get(input, "page"))),
        "short_shape" => Ok(json!(short_shape(&get(input, "shape"))?)),
        "instance_button_text" => Ok(json!(instance_button_text(&get(input, "inst"))?)),
        "mask_bark_url" => Ok(json!(mask_bark_url(&get(input, "url"))?)),
        "bark_configured" => Ok(json!(bark_configured(&get(input, "cfg")))),
        _ => Err("unknown_op".into()),
    }
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 {
        let (code, out) = err("bad_input", "stdin exceeds 1MiB");
        println!("{out}");
        std::process::exit(code);
    }
    let (code, out) = run(&raw);
    println!("{out}");
    std::process::exit(code);
}

fn err(code_name: &str, msg: &str) -> (i32, String) {
    (1, json!({"schema_version":1,"ok":false,"error":{"code":code_name,"message":msg}}).to_string())
}

fn run(raw: &str) -> (i32, String) {
    let req: Value = match serde_json::from_str(raw) {
        Ok(v) => v,
        Err(e) => return err("bad_json", &e.to_string()),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let empty = Map::new();
    let input = req.get("input").and_then(|v| v.as_object()).unwrap_or(&empty);
    match dispatch(op, input) {
        Ok(result) => (0, json!({"schema_version":1,"ok":true,"result":result}).to_string()),
        Err(code) if code == "unknown_op" => err("unknown_op", "unknown op"),
        Err(code) => err(&code, "bad input"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn menu_clamp() {
        assert_eq!(menu_page(&json!(99))["page"], json!(2));
        assert_eq!(menu_page(&json!(-1))["keys"][0], json!("boot"));
    }
    #[test]
    fn shape_variants() {
        assert_eq!(short_shape(&json!("VM.Standard.A1.Flex")).unwrap(), "A1");
        assert_eq!(short_shape(&json!("")).unwrap(), "?");
    }
    #[test]
    fn button_state() {
        let inst = json!({"display-name":"a","shape":"VM.Standard.E2.1.Micro","state":"RUNNING"});
        assert_eq!(instance_button_text(&inst).unwrap(), "a · E2 · 运行中");
    }
    #[test]
    fn mask_and_cfg() {
        assert_eq!(mask_bark_url(&json!("https://api.day.app/fake1234")).unwrap(),
                   "https://api.day.app/…1234");
        assert!(bark_configured(&json!({"url":"https://x","key":"a".repeat(32)})));
    }
}
