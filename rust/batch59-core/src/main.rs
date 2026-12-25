//! Batch59 pure-logic core: web/routes/pages (VERSION 3.42 mirror).
//! stdin/stdout JSON only; no network/file/env/time. SHA256 hand-written.
use serde_json::{json, Map, Value};
use std::io::Read;

const ROUTES: [(&str, &str, &str, bool); 23] = [
    ("/overview", "overview.html", "概览", false),
    ("/instances", "instances.html", "实例管理", true),
    ("/create", "create.html", "创建实例", true),
    ("/quota", "quota.html", "配额", false),
    ("/monthly-cost", "monthly_cost.html", "本月消费", false),
    ("/volumes", "volumes.html", "启动盘", false),
    ("/gfw", "gfw.html", "GFW 自动换 IP", false),
    ("/bark", "bark.html", "Bark 通知设置", false),
    ("/tasks", "tasks.html", "任务管理", false),
    ("/dns", "dns.html", "DNS 管理", false),
    ("/objectstorage", "objectstorage.html", "对象存储", false),
    ("/email", "email.html", "Email Delivery", false),
    ("/mailbox", "mailbox.html", "收信邮箱", false),
    ("/terminal", "terminal.html", "SSH 终端", false),
    ("/sftp", "sftp.html", "文件管理", false),
    ("/cert", "cert.html", "证书管理", false),
    ("/accounts", "accounts.html", "云账户", false),
    ("/inspect", "inspect.html", "巡检计划", false),
    ("/rescue", "rescue.html", "救机", false),
    ("/monitor", "monitor.html", "流量看门狗", false),
    ("/firewall", "firewall.html", "防火墙", false),
    ("/security-guard", "security_guard.html", "安全防护", false),
    ("/domains", "domains.html", "域名", false),
];
const CONFIG_KEYS: [&str; 5] = ["clarity_id", "matomo_url", "matomo_site_id",
    "minilytics_site_id", "textverified_note"];

fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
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
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}

/// posix normpath approximation for absolute paths.
fn normpath(p: &str) -> String {
    let abs = p.starts_with('/');
    let mut parts: Vec<&str> = Vec::new();
    for comp in p.split('/') {
        match comp {
            "" | "." => {}
            ".." => {
                if matches!(parts.last(), Some(&"..")) || (!abs && parts.is_empty()) {
                    if !abs { parts.push(".."); }
                } else if !parts.is_empty() {
                    parts.pop();
                }
            }
            c => parts.push(c),
        }
    }
    let joined = parts.join("/");
    if abs {
        if joined.is_empty() { "/".into() } else { format!("/{joined}") }
    } else if joined.is_empty() { ".".into() } else { joined }
}
fn abspath(p: &str) -> String {
    if p.starts_with('/') { normpath(p) } else { normpath(&format!("/{p}")) }
}
fn dirname(p: &str) -> String {
    let t = p.trim_end_matches('/');
    if t.is_empty() { return if p.starts_with('/') { "/".into() } else { "".into() }; }
    match t.rfind('/') {
        None => "".into(),
        Some(0) => "/".into(),
        Some(i) => t[..i].to_string(),
    }
}
fn basename(p: &str) -> &str {
    let t = p.trim_end_matches('/');
    match t.rfind('/') { Some(i) => &t[i + 1..], None => t }
}
fn splitext_root(name: &str) -> &str {
    // posix splitext: leading dots are not an extension separator.
    let bytes = name.as_bytes();
    let mut i = 0;
    while i < bytes.len() && bytes[i] == b'.' { i += 1; }
    match name[i..].rfind('.') {
        Some(j) => &name[..i + j],
        None => name,
    }
}

// ---- SHA256 (hand-written, std only) ----
struct Sha256 { h: [u32; 8], buf: Vec<u8>, len: u64 }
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
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2];
impl Sha256 {
    fn new() -> Self {
        Sha256 { h: [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                     0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19],
                 buf: Vec::new(), len: 0 }
    }
    fn block(&mut self, b: &[u8]) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([b[i*4], b[i*4+1], b[i*4+2], b[i*4+3]]);
        }
        for i in 16..64 {
            let s0 = w[i-15].rotate_right(7) ^ w[i-15].rotate_right(18) ^ (w[i-15] >> 3);
            let s1 = w[i-2].rotate_right(17) ^ w[i-2].rotate_right(19) ^ (w[i-2] >> 10);
            w[i] = w[i-16].wrapping_add(s0).wrapping_add(w[i-7]).wrapping_add(s1);
        }
        let (mut a, mut b2, mut c, mut d, mut e, mut f, mut g, mut h) =
            (self.h[0], self.h[1], self.h[2], self.h[3],
             self.h[4], self.h[5], self.h[6], self.h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = h.wrapping_add(s1).wrapping_add(ch)
                .wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b2) ^ (a & c) ^ (b2 & c);
            let t2 = s0.wrapping_add(maj);
            h = g; g = f; f = e; e = d.wrapping_add(t1);
            d = c; c = b2; b2 = a; a = t1.wrapping_add(t2);
        }
        for (i, v) in [a, b2, c, d, e, f, g, h].iter().enumerate() {
            self.h[i] = self.h[i].wrapping_add(*v);
        }
    }
    fn update(&mut self, data: &[u8]) {
        self.len += data.len() as u64;
        self.buf.extend_from_slice(data);
        while self.buf.len() >= 64 {
            let block: Vec<u8> = self.buf.drain(..64).collect();
            self.block(&block);
        }
    }
    fn hexdigest(mut self) -> String {
        let bitlen = self.len * 8;
        self.buf.push(0x80);
        while self.buf.len() % 64 != 56 { self.buf.push(0); }
        self.buf.extend_from_slice(&bitlen.to_be_bytes());
        while self.buf.len() >= 64 {
            let block: Vec<u8> = self.buf.drain(..64).collect();
            self.block(&block);
        }
        self.h.iter().map(|x| format!("{x:08x}")).collect()
    }
}

fn content_bytes(v: &Value) -> Vec<u8> {
    match v {
        Value::String(t) => t.as_bytes().to_vec(),
        Value::Array(a) => a.iter().filter_map(|b| match b {
            Value::Bool(x) => Some(if *x { 1 } else { 0 }),
            Value::Number(n) => n.as_f64().map(|x| (x as i64 & 0xFF) as u8),
            _ => None,
        }).collect(),
        _ => Vec::new(),
    }
}

fn placeholder(title: &str, name: &str) -> String {
    format!("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head><meta charset=\"utf-8\"><title>{title}</title></head>\n<body>\n<h1>{title}</h1>\n<p>页面模板 {name} 尚未就绪（前端开发中），请稍后再来。</p>\n<p><a href=\"/login\">去登录</a> · <a href=\"/overview\">去概览</a></p>\n</body>\n</html>")
}

fn config_values(config: &Value, keys: &[&str]) -> Map<String, Value> {
    let mut out = Map::new();
    for k in keys {
        out.insert(k.to_string(),
                   config.get(*k).cloned().unwrap_or(Value::Null));
    }
    out
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "templates_dir" => {
            let m = abspath(s(get(inp, "module_file")));
            json!(format!("{}/templates", dirname(&dirname(&m))))
        }
        "read_app_version" => {
            let td = s(get(inp, "templates_dir"));
            let path = format!("{}/VERSION", dirname(&dirname(td)));
            let version = if truthy(get(inp, "error")) { "".to_string() }
                else { s(get(inp, "text")).trim().to_string() };
            json!({"path": path, "version": version})
        }
        "asset_version" => {
            let mut h = Sha256::new();
            if let Some(entries) = get(inp, "walk_entries").as_array() {
                for entry in entries {
                    if !entry.is_object() { continue; }
                    let d = s(get(entry, "dir"));
                    let files = match get(entry, "files").as_array() {
                        Some(f) => f, None => continue,
                    };
                    let mut named: Vec<&Value> =
                        files.iter().filter(|f| f.is_object()).collect();
                    named.sort_by(|a, b| s(get(a, "name")).cmp(s(get(b, "name"))));
                    for f in named {
                        let name = s(get(f, "name"));
                        let rel = if d.is_empty() || d == "." {
                            name.to_string()
                        } else {
                            format!("{}/{}", d.trim_end_matches('/'), name)
                        };
                        h.update(rel.as_bytes());
                        if !truthy(get(f, "error")) {
                            h.update(&content_bytes(get(f, "content")));
                        }
                    }
                }
            }
            json!(h.hexdigest()[..12].to_string())
        }
        "placeholder_html" => json!(placeholder(s(get(inp, "title")),
                                                 s(get(inp, "name")))),
        "is_logged_in" => json!(truthy(get(inp, "token"))
                                 && truthy(get(inp, "username"))),
        "current_username" => {
            if truthy(get(inp, "token")) { get(inp, "username").clone() }
            else { Value::Null }
        }
        "render_context" => {
            let name = s(get(inp, "name"));
            let mut ctx = Map::new();
            ctx.insert("request".into(), json!("<request>"));
            ctx.insert("title".into(), get(inp, "title").clone());
            ctx.insert("current_page".into(),
                       json!(splitext_root(basename(name))));
            ctx.insert("username".into(), get(inp, "username").clone());
            ctx.insert("app_version".into(), get(inp, "app_version").clone());
            ctx.insert("asset_version".into(),
                       get(inp, "asset_version").clone());
            for (k, v) in config_values(get(inp, "config"), &CONFIG_KEYS) {
                ctx.insert(k, v);
            }
            if let Some(extra) = get(inp, "context").as_object() {
                for (k, v) in extra { ctx.insert(k.clone(), v.clone()); }
            }
            Value::Object(ctx)
        }
        "render_decision" => {
            let name = s(get(inp, "name"));
            if truthy(get(inp, "render_error")) {
                json!({"status": 200, "template": null,
                       "html": placeholder(s(get(inp, "title")), name)})
            } else {
                let context = if get(inp, "context").is_object() {
                    get(inp, "context").clone()
                } else { json!({}) };
                json!({"status": 200, "template": name,
                       "title": get(inp, "title"), "context": context})
            }
        }
        "require_login" => {
            if truthy(get(inp, "logged_in")) { Value::Null }
            else { json!({"status": 302, "redirect": "/login"}) }
        }
        "page_route" => {
            let path = s(get(inp, "path"));
            if path == "/" {
                json!({"status": 302, "redirect": "/overview"})
            } else if path == "/login" {
                json!({"status": 200, "template": "login.html",
                       "title": "登录",
                       "context": config_values(get(inp, "config"),
                                                &CONFIG_KEYS[..4])})
            } else if !truthy(get(inp, "logged_in")) {
                json!({"status": 302, "redirect": "/login"})
            } else if let Some((_, template, title, dd)) =
                ROUTES.iter().find(|(p, _, _, _)| *p == path) {
                let context = if *dd {
                    json!({"dd_enabled": truthy(get(inp, "dd_enabled"))})
                } else { json!({}) };
                json!({"status": 200, "template": template,
                       "title": title, "context": context})
            } else {
                json!({"status": 404, "template": null,
                       "body": {"ok": false, "error": "not found"}})
            }
        }
        "page_routes_table" => json!(ROUTES.iter().map(|(p, t, title, dd)| {
            json!({"path": p, "template": t, "title": title,
                   "dd_context": dd})
        }).collect::<Vec<_>>()),
        "pages_constants" => json!({
            "redirect_status": 302, "asset_version_len": 12,
            "login_path": "/login", "root_redirect": "/overview",
            "route_count": ROUTES.len(), "config_keys": CONFIG_KEYS}),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false,
        "error": {"code": code, "message": message}}));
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
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let inp = req.get("input").cloned().unwrap_or_else(|| json!({}));
    if !inp.is_object() {
        fail("bad_input", "input must be an object");
    }
    match dispatch(op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn sha256_known() {
        let mut h = Sha256::new();
        h.update(b"abc");
        assert_eq!(&h.hexdigest()[..12], "ba7816bf8f01");
        let h2 = Sha256::new();
        assert_eq!(&h2.hexdigest()[..12], "e3b0c44298fc");
    }
    #[test]
    fn paths() {
        assert_eq!(dirname("/a/b/c.py"), "/a/b");
        assert_eq!(dirname("/a"), "/");
        assert_eq!(splitext_root("overview.html"), "overview");
        assert_eq!(splitext_root(".hidden"), ".hidden");
        assert_eq!(splitext_root("a.b.c"), "a.b");
    }
    #[test]
    fn routes_table() {
        assert_eq!(ROUTES.len(), 23);
        assert!(ROUTES.iter().any(|(p, _, _, dd)| *p == "/instances" && *dd));
    }
    #[test]
    fn placeholder_exact() {
        let html = placeholder("概览", "overview.html");
        assert!(html.starts_with("<!DOCTYPE html>\n<html lang=\"zh-CN\">"));
        assert!(html.contains("页面模板 overview.html 尚未就绪"));
        assert!(html.ends_with("</html>"));
    }
}
