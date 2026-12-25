//! Batch101 handlers_client middle1 pure logic (VERSION 3.52, zh).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic fixtures;
//! credentials as presence only.
use serde_json::{json, Map, Value};
use std::io::Read;

const KEY_TYPES: [&str; 7] = [
    "ssh-rsa",
    "ssh-ed25519",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
];
const PROXY_SCHEMES: [&str; 3] = ["http://", "https://", "socks5://"];
const REQUIRED_KEYS: [&str; 5] = ["user", "fingerprint", "tenancy", "region", "key_file"];
const ALLOWED_KEYS: [&str; 9] = [
    "user", "fingerprint", "tenancy", "region", "key_file", "pass_phrase",
    "compartment", "compartment_id", "security_token_file",
];

fn s(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}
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
fn to_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Some(i)
            } else if let Some(f) = n.as_f64() {
                if f == f.trunc() {
                    Some(f as i64)
                } else {
                    None
                }
            } else {
                None
            }
        }
        Value::String(t) => t.trim().parse::<i64>().ok(),
        _ => None,
    }
}
fn btn(text: &str, data: &str) -> Value {
    json!({"text": text, "callback_data": data})
}
fn keys_of(inp: &Value) -> Vec<Value> {
    match get(inp, "keys") {
        Value::Array(a) => a.clone(),
        _ => vec![],
    }
}
fn entry_key(e: &Value) -> String {
    match e {
        Value::Object(_) => s(get(e, "key")).to_string(),
        Value::String(t) => t.clone(),
        _ => String::new(),
    }
}
fn key_parts(e: &Value) -> (String, String, String) {
    let text = entry_key(e);
    let parts: Vec<&str> = text.split_whitespace().collect();
    let ktype = parts.first().copied().unwrap_or("?").to_string();
    let blob = parts.get(1).copied().unwrap_or("").to_string();
    let comment = if parts.len() > 2 {
        parts[2..].join(" ")
    } else {
        String::new()
    };
    (ktype, blob, comment)
}
fn tail8(blob: &str) -> String {
    let chars: Vec<char> = blob.chars().collect();
    if chars.len() > 8 {
        chars[chars.len() - 8..].iter().collect()
    } else {
        blob.to_string()
    }
}
fn key_label(e: &Value) -> String {
    let (ktype, blob, comment) = key_parts(e);
    let mut label = if blob.is_empty() {
        ktype
    } else {
        format!("{} …{}", ktype, tail8(&blob))
    };
    if !comment.is_empty() {
        label += &format!("（{}）", comment);
    }
    label
}
fn normalize_ws(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

// --- pubkey ---
fn validate_pubkey(inp: &Value) -> Value {
    let text = s(get(inp, "text")).trim().to_string();
    let normalized = normalize_ws(&text);
    let parts: Vec<&str> = text.split_whitespace().collect();
    let ktype: Option<&str> = parts.first().copied();
    let mut err: Option<String> = None;
    if text.is_empty() {
        err = Some("公钥不能为空。".into());
    } else if text.to_uppercase().contains("PRIVATE KEY") {
        err = Some("这是私钥，不能发送到这里。".into());
    } else if parts.len() < 2 {
        err = Some("公钥格式不正确，应为「类型 base64 [注释]」。".into());
    } else if !KEY_TYPES.contains(&ktype.unwrap()) {
        err = Some(format!("不支持的公钥类型：{}。", ktype.unwrap()));
    } else {
        let mut delegate = get(inp, "delegate_error").clone();
        if delegate.is_null() && s(get(inp, "error_stage")) == "delegate" {
            let et = get(inp, "error_text");
            delegate = if truthy(et) { et.clone() } else { json!(true) };
        }
        if truthy(&delegate) {
            let mut e = if delegate.is_string() {
                s(&delegate).to_string()
            } else {
                "公钥校验失败".to_string()
            };
            if !e.ends_with('。') {
                e.push('。');
            }
            err = Some(e);
        }
    }
    json!({"ok": true, "valid": err.is_none(), "error": err,
           "key_type": ktype, "normalized": normalized})
}

fn load_ssh_keys(inp: &Value) -> Value {
    let keys: Vec<Value> = if truthy(get(inp, "error")) {
        vec![]
    } else {
        match get(inp, "data") {
            Value::Array(a) => a.clone(),
            Value::Object(_) => match get(get(inp, "data"), "keys") {
                Value::Array(a) => a.clone(),
                _ => vec![],
            },
            _ => vec![],
        }
    };
    json!({"ok": true, "count": keys.len(), "keys": keys})
}

fn save_ssh_keys(inp: &Value) -> Value {
    let keys = keys_of(inp);
    json!({"ok": true, "saved": true, "count": keys.len(), "keys": keys,
           "calls": ["atomic_write:ssh_keys"]})
}

fn add_ssh_key(inp: &Value) -> Value {
    let keys = keys_of(inp);
    let normalized = normalize_ws(s(get(inp, "text")));
    if !normalized.is_empty()
        && keys.iter().any(|e| normalize_ws(&entry_key(e)) == normalized)
    {
        return json!({"ok": true, "added": false, "duplicate": true,
                      "count": keys.len(), "keys": keys, "calls": []});
    }
    let now = if get(inp, "now_iso").is_null() {
        get(inp, "now").clone()
    } else {
        get(inp, "now_iso").clone()
    };
    let mut keys = keys;
    keys.push(json!({"key": normalized, "added_at": now}));
    json!({"ok": true, "added": true, "duplicate": false,
           "count": keys.len(), "keys": keys,
           "calls": ["atomic_write:ssh_keys"]})
}

fn remove_ssh_key(inp: &Value) -> Value {
    let keys = keys_of(inp);
    let idx = to_int(get(inp, "idx"));
    match idx {
        Some(i) if i >= 0 && (i as usize) < keys.len() => {
            let removed = keys[i as usize].clone();
            let mut new_keys = keys.clone();
            new_keys.remove(i as usize);
            json!({"ok": true, "removed": removed, "count": new_keys.len(),
                   "keys": new_keys, "calls": ["atomic_write:ssh_keys"]})
        }
        _ => json!({"ok": true, "removed": null, "count": keys.len(),
                    "keys": keys, "calls": []}),
    }
}

fn fmt_key_line(inp: &Value) -> Value {
    let entry = get(inp, "entry");
    let idx = to_int(get(inp, "idx")).unwrap_or(0);
    let (ktype, _blob, comment) = key_parts(entry);
    let label = key_label(entry);
    json!({"ok": true, "text": format!("{}. {}", idx + 1, label),
           "label": label, "key_type": ktype, "comment": comment})
}

fn fmt_key_list_text(keys: &[Value]) -> String {
    if keys.is_empty() {
        return "还没有保存的 SSH 公钥。\n点下方「添加公钥」粘贴一行公钥即可。".into();
    }
    let mut lines = vec![format!("已保存 {} 把 SSH 公钥：", keys.len())];
    for (i, e) in keys.iter().enumerate() {
        lines.push(format!("{}. {}", i + 1, key_label(e)));
    }
    lines.push("点「添加公钥」新增，点公钥按钮可删除。".into());
    lines.join("\n")
}

fn fmt_key_list(inp: &Value) -> Value {
    let keys = keys_of(inp);
    json!({"ok": true, "text": fmt_key_list_text(&keys), "count": keys.len()})
}

fn pubkey_keyboard_rows(keys: &[Value]) -> Value {
    let mut rows = vec![json!([btn("➕ 添加公钥", "pk:add")])];
    for (i, e) in keys.iter().enumerate() {
        let (ktype, blob, comment) = key_parts(e);
        let tail = if !comment.is_empty() {
            comment
        } else if !blob.is_empty() {
            format!("…{}", tail8(&blob))
        } else {
            "?".into()
        };
        rows.push(json!([btn(&format!("🗑 {} {}", ktype, tail),
                             &format!("pk:del:{}", i))]));
    }
    rows.push(json!([btn("❌ 取消", "x")]));
    Value::Array(rows)
}

fn pubkey_keyboard(inp: &Value) -> Value {
    json!({"ok": true, "keyboard": pubkey_keyboard_rows(&keys_of(inp))})
}

fn pubkey_command(inp: &Value) -> Value {
    let keys = keys_of(inp);
    json!({"ok": true, "text": fmt_key_list_text(&keys),
           "keyboard": pubkey_keyboard_rows(&keys),
           "calls": ["clear_pending"]})
}

fn resolve(keys: &[Value], raw: &str) -> Option<(usize, Value)> {
    let idx = raw.trim().parse::<i64>().ok()?;
    let pos = if idx < 0 {
        idx + keys.len() as i64
    } else {
        idx
    };
    if pos < 0 || pos as usize >= keys.len() {
        None
    } else {
        Some((pos as usize, keys[pos as usize].clone()))
    }
}

fn pubkey_callback(inp: &Value) -> Value {
    let keys = keys_of(inp);
    let data = s(get(inp, "data")).to_string();
    let parts: Vec<&str> = data.split(':').collect();
    let mut base = json!({"ok": true, "answer": null, "text": null,
                          "keyboard": null, "pending": null,
                          "keys": keys, "calls": []});
    if data == "pk:add" {
        base["pending"] = json!({"awaiting_pubkey": true});
        base["text"] = json!("请发送一行 SSH 公钥（例如 ssh-ed25519 AAAA... 注释）。\n⚠️ 不要发送私钥。");
        base["keyboard"] = json!([[btn("❌ 取消", "x")]]);
        return base;
    }
    if parts.len() == 3 && parts[0] == "pk" && (parts[1] == "del" || parts[1] == "confirmdel") {
        match resolve(&keys, parts[2]) {
            None => {
                base["answer"] = json!("列表已过期，请重新打开。");
            }
            Some((pos, entry)) => {
                let line = format!("{}. {}", pos + 1, key_label(&entry));
                if parts[1] == "del" {
                    base["text"] = json!(format!("⚠️ 确定删除这把公钥？\n{}", line));
                    base["keyboard"] = json!([
                        [btn("🗑 确定删除", &format!("pk:confirmdel:{}", pos))],
                        [btn("❌ 取消", "x")]
                    ]);
                } else if get(inp, "removed").is_null()
                    && inp.get("removed").is_some()
                {
                    base["text"] = json!("这把公钥不存在了。");
                    base["keyboard"] = pubkey_keyboard_rows(&keys);
                } else {
                    let mut new_keys = keys.clone();
                    new_keys.remove(pos);
                    base["text"] = json!(format!("✅ 已删除公钥：{}", line));
                    base["keyboard"] = pubkey_keyboard_rows(&new_keys);
                    base["keys"] = Value::Array(new_keys);
                    base["calls"] = json!(["atomic_write:ssh_keys"]);
                }
            }
        }
        return base;
    }
    base["answer"] = json!("参数错误，请重新打开菜单。");
    base
}

fn handle_pubkey_text(inp: &Value) -> Value {
    let valid = if inp.get("valid").is_some() {
        get(inp, "valid").clone()
    } else if inp.get("ok_input").is_some() {
        get(inp, "ok_input").clone()
    } else {
        json!(true)
    };
    if !truthy(&valid) {
        let err = {
            let e = s(get(inp, "error"));
            if e.is_empty() { "公钥格式不正确。" } else { e }
        };
        return json!({"ok": true,
                      "text": format!("❌ {}\n请重新发送一行公钥。", err),
                      "pending": {"awaiting_pubkey": true}, "calls": []});
    }
    let text = if get(inp, "added") == &json!(false) {
        "⚠️ 这把公钥已经保存过了。"
    } else {
        "✅ 公钥已保存。"
    };
    json!({"ok": true, "text": text, "pending": null,
           "calls": ["pop:awaiting_pubkey"]})
}

// --- proxy ---
fn validate_proxy_inner(url: &Value) -> (bool, Option<String>) {
    let text = s(url).trim().to_string();
    if text.is_empty() {
        return (false, Some("代理地址不能为空。".into()));
    }
    let lower = text.to_lowercase();
    for scheme in PROXY_SCHEMES {
        if lower.starts_with(scheme) {
            let rest = &text[scheme.len()..];
            if !rest.is_empty() && !text.chars().any(|c| c.is_whitespace()) {
                return (true, None);
            }
            break;
        }
    }
    (false, Some("代理地址格式不正确，应以 http://、https:// 或 socks5:// 开头。".into()))
}

fn validate_proxy(inp: &Value) -> Value {
    let url = if inp.get("url").is_some() {
        get(inp, "url")
    } else {
        get(inp, "text")
    };
    let (valid, err) = validate_proxy_inner(url);
    json!({"ok": true, "valid": valid, "error": err,
           "url": s(url).trim()})
}

fn load_proxy(inp: &Value) -> Value {
    let mut current: Option<String> = None;
    if !truthy(get(inp, "error")) {
        if let Value::Object(_) = get(inp, "data") {
            let v = s(get(get(inp, "data"), "proxy_url")).trim();
            if !v.is_empty() {
                current = Some(v.to_string());
            }
        }
    }
    json!({"ok": true, "current": current})
}

fn save_proxy(inp: &Value) -> Value {
    let url_trim = s(get(inp, "url")).trim().to_string();
    let url: Option<String> = if url_trim.is_empty() {
        None
    } else {
        Some(url_trim)
    };
    let mut calls = vec![];
    if truthy(get(inp, "parent")) {
        calls.push("makedirs:700");
    }
    calls.push("atomic_write:proxy");
    json!({"ok": true, "saved": true, "current": url,
           "payload": match &url {
               Some(u) => json!({"proxy_url": u}),
               None => json!({}),
           },
           "calls": calls})
}

fn proxy_keyboard_rows(current: &Value) -> Value {
    let mut rows = vec![json!([btn("✏️ 设置代理", "px:set")])];
    if truthy(current) {
        rows.push(json!([btn("🗑 清除代理", "px:clear")]));
    }
    rows.push(json!([btn("❌ 取消", "x")]));
    Value::Array(rows)
}

fn proxy_keyboard(inp: &Value) -> Value {
    json!({"ok": true, "keyboard": proxy_keyboard_rows(get(inp, "current"))})
}

fn oproxy_command(inp: &Value) -> Value {
    let current = get(inp, "current");
    let text = if truthy(current) {
        format!("当前 OCI 代理：{}\n修改后重启机器人/面板生效。", s(current))
    } else {
        "当前未设置 OCI 代理（直连）。\n设置后重启机器人/面板生效。".into()
    };
    json!({"ok": true, "text": text,
           "keyboard": proxy_keyboard_rows(current),
           "calls": ["clear_pending"]})
}

fn oproxy_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data")).to_string();
    let current = get(inp, "current").clone();
    let current_out = if truthy(&current) {
        current.clone()
    } else {
        Value::Null
    };
    let mut base = json!({"ok": true, "answer": null, "text": null,
                          "keyboard": null, "pending": null,
                          "current": current_out, "calls": []});
    match data.as_str() {
        "px:set" => {
            base["pending"] = json!({"awaiting_proxy": true});
            base["text"] = json!("请发送代理地址（http://、https:// 或 socks5:// 开头）。");
            base["keyboard"] = json!([[btn("❌ 取消", "x")]]);
        }
        "px:clear" => {
            if !truthy(&current) {
                base["answer"] = json!("当前没有设置代理，无需清除。");
            } else {
                base["text"] = json!(format!("⚠️ 确定清除当前代理？\n{}", s(&current)));
                base["keyboard"] = json!([
                    [btn("🗑 确定清除", "px:confirmclear")],
                    [btn("❌ 取消", "x")]
                ]);
            }
        }
        "px:confirmclear" => {
            base["text"] = json!("✅ 已清除代理，重启后生效。");
            base["current"] = Value::Null;
            base["keyboard"] = proxy_keyboard_rows(&Value::Null);
            base["calls"] = json!(["atomic_write:proxy"]);
        }
        _ => {
            base["answer"] = json!("参数错误，请重新打开菜单。");
        }
    }
    base
}

fn handle_proxy_text(inp: &Value) -> Value {
    let text = s(get(inp, "text")).trim().to_string();
    let (valid, err) = validate_proxy_inner(&json!(text));
    if !valid {
        return json!({"ok": true,
                      "text": format!("❌ {}\n请重新发送代理地址。", err.unwrap()),
                      "pending": {"awaiting_proxy": true}, "calls": []});
    }
    json!({"ok": true,
           "text": format!("✅ 代理已保存：{}\n重启后生效。", text),
           "pending": null, "current": text,
           "calls": ["atomic_write:proxy", "pop:awaiting_proxy"]})
}

// --- OCI config ---
fn extract_block(text: &str) -> (Option<String>, bool) {
    let lines: Vec<&str> = text.split('\n').collect();
    let mut start: Option<usize> = None;
    for (i, line) in lines.iter().enumerate() {
        if line.trim().to_lowercase().starts_with("oci=begin") {
            start = Some(i);
        }
    }
    let start = match start {
        None => return (Some(text.to_string()), false),
        Some(v) => v,
    };
    for j in (start + 1)..lines.len() {
        if lines[j].trim().to_lowercase().starts_with("oci=end") {
            return (Some(lines[start + 1..j].join("\n")), true);
        }
    }
    (None, true)
}

fn extract_oci_block(inp: &Value) -> Value {
    let (block, found) = extract_block(s(get(inp, "text")));
    json!({"ok": true, "text": block, "found": found})
}

type Sections = Vec<(String, Vec<(String, String)>)>;

fn parse_ini(block: &str) -> Result<Sections, String> {
    let mut sections: Sections = vec![];
    let mut current: Option<usize> = None;
    let mut last_key: Option<String> = None;
    for raw in block.split('\n') {
        let line = raw.trim();
        if line.is_empty() || line.starts_with(';') || line.starts_with('#') {
            continue;
        }
        if line.starts_with('[') && line.ends_with(']') && line.len() >= 2 {
            let name = line[1..line.len() - 1].trim().to_string();
            if name.is_empty() {
                return Err("配置解析失败：空段落名".into());
            }
            last_key = None;
            match sections.iter().position(|(n, _)| *n == name) {
                Some(pos) => current = Some(pos),
                None => {
                    sections.push((name, vec![]));
                    current = Some(sections.len() - 1);
                }
            }
            continue;
        }
        if (raw.starts_with(' ') || raw.starts_with('\t'))
            && current.is_some()
            && last_key.is_some()
        {
            let ci = current.unwrap();
            let lk = last_key.clone().unwrap();
            if let Some(pair) = sections[ci].1.iter_mut().find(|(k, _)| *k == lk) {
                pair.1 = format!("{}\n{}", pair.1, line);
            }
            continue;
        }
        // key [=:] value
        let mut split_at: Option<usize> = None;
        for (i, c) in line.char_indices() {
            if c == '=' || c == ':' {
                split_at = Some(i);
                break;
            }
            if !(c.is_ascii_alphanumeric() || c == '_' || c == '.' || c == '-' || c == ' ' || c == '\t') {
                break;
            }
        }
        let (key_raw, value) = match split_at {
            Some(i) => {
                let k = line[..i].trim();
                if k.is_empty()
                    || !k.chars().all(|c| {
                        c.is_ascii_alphanumeric() || c == '_' || c == '.' || c == '-'
                    })
                {
                    return Err(format!("配置解析失败：{}", line));
                }
                (k.to_lowercase(), line[i + 1..].trim().to_string())
            }
            None => return Err(format!("配置解析失败：{}", line)),
        };
        let ci = match current {
            None => return Err("配置缺少 [profile] 段落。".into()),
            Some(v) => v,
        };
        match sections[ci].1.iter_mut().find(|(k, _)| *k == key_raw) {
            Some(pair) => pair.1 = value,
            None => sections[ci].1.push((key_raw.clone(), value)),
        }
        last_key = Some(key_raw);
    }
    Ok(sections)
}

fn field<'a>(fields: &'a [(String, String)], key: &str) -> &'a str {
    fields
        .iter()
        .find(|(k, _)| k == key)
        .map(|(_, v)| v.as_str())
        .unwrap_or("")
}

fn profile_ok(name: &str) -> bool {
    let mut chars = name.chars();
    match chars.next() {
        Some(c) if c.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    name.chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '.' || c == '-')
}

fn parse_oci_config(inp: &Value) -> Value {
    let mut text = s(get(inp, "text")).to_string();
    if let Some(rest) = text.strip_prefix('\u{feff}') {
        text = rest.to_string();
    }
    let mut base = json!({"ok": true, "valid": false, "error": null,
                          "profile": null, "fields": {}, "missing": [],
                          "profiles": [], "extra": [], "cloudflare": null});
    if text.trim().is_empty() {
        base["error"] = json!("配置内容为空。");
        return base;
    }
    let (block, _found) = extract_block(&text);
    let block = match block {
        None => {
            base["error"] = json!("OCI 配置块未结束（缺少 oci=end）。");
            return base;
        }
        Some(b) => b,
    };
    let sections = match parse_ini(&block) {
        Err(e) => {
            base["error"] = json!(e);
            return base;
        }
        Ok(v) => v,
    };
    if sections.is_empty() {
        base["error"] = json!("没有找到任何 [profile] 段落。");
        return base;
    }
    for (name, fields) in &sections {
        if name.to_lowercase().contains("azure")
            || fields.iter().any(|(k, _)| k.starts_with("azure"))
        {
            base["error"] = json!("这是 Azure 配置，不是 OCI 配置。");
            return base;
        }
    }
    let mut cf = Value::Null;
    let mut profiles: Vec<String> = vec![];
    for (name, fields) in &sections {
        if name.to_lowercase() == "cloudflare" {
            let token = field(fields, "cf_token").trim();
            let key = {
                let k = field(fields, "cf_key").trim();
                if k.is_empty() {
                    field(fields, "cf_account_key").trim()
                } else {
                    k
                }
            };
            let email = field(fields, "cf_email").trim();
            if token.is_empty() && (key.is_empty() || email.is_empty()) {
                base["error"] = json!("Cloudflare 配置不完整：需要 cf_token，或 cf_key + cf_email。");
                return base;
            }
            cf = json!({"cf_token_present": !token.is_empty(),
                        "cf_key_present": !key.is_empty(),
                        "cf_email_present": !email.is_empty()});
        } else {
            profiles.push(name.clone());
        }
    }
    base["cloudflare"] = cf;
    base["profiles"] = json!(profiles);
    if profiles.is_empty() {
        base["valid"] = json!(true);
        return base;
    }
    for name in &profiles {
        if !profile_ok(name) {
            base["error"] = json!(format!("profile 名不合法：{}", name));
            return base;
        }
    }
    let first = profiles[0].clone();
    let fields: Vec<(String, String)> = sections
        .iter()
        .find(|(n, _)| *n == first)
        .map(|(_, f)| {
            f.iter()
                .map(|(k, v)| (k.clone(), v.trim().to_string()))
                .collect()
        })
        .unwrap_or_default();
    for (k, v) in &fields {
        if v.contains('\n') || v.contains('\r') {
            base["error"] = json!(format!("字段 {} 的值不能包含换行。", k));
            base["profile"] = json!(first);
            return base;
        }
    }
    let unknown: Vec<&str> = fields
        .iter()
        .map(|(k, _)| k.as_str())
        .filter(|k| !ALLOWED_KEYS.contains(k))
        .collect();
    if !unknown.is_empty() {
        base["error"] = json!(format!("未知字段：{}", unknown.join(", ")));
        base["profile"] = json!(first);
        return base;
    }
    let key_file = field(&fields, "key_file");
    if !key_file.is_empty() && !key_file.to_lowercase().ends_with(".pem") {
        base["error"] = json!("key_file 必须是 .pem 文件。");
        base["profile"] = json!(first);
        return base;
    }
    let missing: Vec<&str> = REQUIRED_KEYS
        .iter()
        .copied()
        .filter(|k| field(&fields, k).is_empty())
        .collect();
    let mut out_fields = Map::new();
    for (k, v) in &fields {
        if k == "pass_phrase" {
            out_fields.insert(k.clone(), json!({"present": !v.is_empty()}));
        } else {
            out_fields.insert(k.clone(), json!(v));
        }
    }
    base["profile"] = json!(first);
    base["fields"] = Value::Object(out_fields);
    base["missing"] = json!(missing);
    base["extra"] = json!(profiles[1..].to_vec());
    if !missing.is_empty() {
        base["error"] = json!(format!(
            "profile {} 缺少字段：{}",
            first,
            missing.join(", ")
        ));
        return base;
    }
    base["valid"] = json!(true);
    base
}

fn norm_sections(v: &Value) -> Value {
    let mut out = Map::new();
    if let Value::Object(map) = v {
        for (name, fields) in map {
            let mut fo = Map::new();
            if let Value::Object(fm) = fields {
                for (k, val) in fm {
                    fo.insert(k.clone(), json!(s(val).trim()));
                }
            }
            out.insert(name.clone(), Value::Object(fo));
        }
    }
    Value::Object(out)
}

fn read_oci_sections(inp: &Value) -> Value {
    let exists = if inp.get("path_exists").is_some() {
        truthy(get(inp, "path_exists"))
    } else {
        true
    };
    if !exists || truthy(get(inp, "error")) {
        return json!({"ok": true, "sections": {}});
    }
    json!({"ok": true, "sections": norm_sections(get(inp, "sections"))})
}

fn existing_oci_identities(inp: &Value) -> Value {
    let by_path = get(inp, "sections_by_path");
    let mut groups: Vec<Value> = vec![];
    match by_path {
        Value::Object(map) => {
            for (_, v) in map {
                groups.push(v.clone());
            }
        }
        Value::Array(items) => {
            for item in items {
                if let Value::Object(_) = item {
                    if item.get("sections").is_some() {
                        groups.push(get(item, "sections").clone());
                    } else {
                        groups.push(item.clone());
                    }
                }
            }
        }
        _ => {}
    }
    let mut names: Vec<String> = vec![];
    let mut identities: Vec<Value> = vec![];
    let mut known: Vec<String> = vec![];
    for g in &groups {
        let norm = norm_sections(g);
        if let Value::Object(map) = norm {
            for (name, fields) in &map {
                if !names.contains(name) {
                    names.push(name.clone());
                }
                let tenancy = s(get(fields, "tenancy")).trim().to_string();
                let user = s(get(fields, "user")).trim().to_string();
                if !tenancy.is_empty() && !user.is_empty() {
                    let ident = json!({"tenancy": tenancy, "user": user});
                    if !identities.contains(&ident) {
                        identities.push(ident);
                    }
                    if !known.contains(name) {
                        known.push(name.clone());
                    }
                }
            }
        }
    }
    json!({"ok": true, "names": names, "identities": identities,
           "known_names": known,
           "calls": ["read_sections:~/.oci/config",
                     "read_sections:/root/.oci/config",
                     "read_sections:./oci_config"]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "validate_pubkey" => validate_pubkey(inp),
        "load_ssh_keys" => load_ssh_keys(inp),
        "save_ssh_keys" => save_ssh_keys(inp),
        "add_ssh_key" => add_ssh_key(inp),
        "remove_ssh_key" => remove_ssh_key(inp),
        "fmt_key_line" => fmt_key_line(inp),
        "fmt_key_list" => fmt_key_list(inp),
        "pubkey_keyboard" => pubkey_keyboard(inp),
        "pubkey_command" => pubkey_command(inp),
        "pubkey_callback" => pubkey_callback(inp),
        "handle_pubkey_text" => handle_pubkey_text(inp),
        "validate_proxy" => validate_proxy(inp),
        "load_proxy" => load_proxy(inp),
        "save_proxy" => save_proxy(inp),
        "proxy_keyboard" => proxy_keyboard(inp),
        "oproxy_command" => oproxy_command(inp),
        "oproxy_callback" => oproxy_callback(inp),
        "handle_proxy_text" => handle_proxy_text(inp),
        "extract_oci_block" => extract_oci_block(inp),
        "parse_oci_config" => parse_oci_config(inp),
        "read_oci_sections" => read_oci_sections(inp),
        "existing_oci_identities" => existing_oci_identities(inp),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = std::io::stdin().take(1024 * 1024 + 1).read_to_string(&mut buf);
    let fail = |code: &str, msg: &str| -> ! {
        println!(
            "{}",
            json!({"ok": false, "error": {"code": code, "message": msg}})
        );
        std::process::exit(1);
    };
    if buf.len() > 1024 * 1024 {
        fail("bad_input", "input too large");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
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
    fn pubkey_private_rejected() {
        let r = validate_pubkey(&json!({"text": "-----BEGIN PRIVATE KEY-----"}));
        assert_eq!(r["valid"], json!(false));
    }
    #[test]
    fn proxy_schemes() {
        assert_eq!(validate_proxy(&json!({"url": "socks5://127.0.0.1:1080"}))["valid"], json!(true));
        assert_eq!(validate_proxy(&json!({"url": "ftp://x"}))["valid"], json!(false));
    }
    #[test]
    fn oci_block_last_begin() {
        let (b, f) = extract_block("oci=begin\nold\noci=begin\nnew\noci=end");
        assert!(f);
        assert_eq!(b.as_deref(), Some("new"));
    }
    #[test]
    fn parse_minimal() {
        let r = parse_oci_config(&json!({"text": "[DEFAULT]\nuser=u\nfingerprint=f\ntenancy=t\nregion=r\nkey_file=~/.oci/key.pem\n"}));
        assert_eq!(r["valid"], json!(true));
    }
}
