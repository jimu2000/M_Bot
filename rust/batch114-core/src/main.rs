use serde_json::{json, Map, Value};
use std::io::Read;

const VERSION: &str = "3.56";
const DEFAULT_LANG: &str = "zh";
const LANG_FILE: &str = "user_lang.json";
const ZH_ALIASES: [&str; 6] = ["zh", "zh-cn", "zh-tw", "zh-hans", "chinese", "中文"];
const EN_ALIASES: [&str; 4] = ["en", "en-us", "en-gb", "english"];
const STRINGS_JSON: &str = include_str!("../strings_table.json");

fn raw_entries() -> Vec<(String, String, String)> {
    let v: Value = serde_json::from_str(STRINGS_JSON).unwrap_or(Value::Null);
    let mut out = Vec::new();
    if let Value::Array(rows) = v {
        for r in rows {
            if let Value::Array(c) = r {
                if c.len() >= 3 {
                    out.push((ss(&c[0]), ss(&c[1]), ss(&c[2])));
                }
            }
        }
    }
    out
}
fn strings_table() -> Map<String, Value> {
    let mut table = Map::new();
    for (k, zh, en) in raw_entries() {
        table.insert(k, json!({"zh": zh, "en": en}));
    }
    table
}
fn dump_str(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}
fn num_str(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() { return i.to_string(); }
    if let Some(u) = n.as_u64() { return u.to_string(); }
    let f = n.as_f64().unwrap_or(0.0);
    if f.fract() == 0.0 && f.abs() < 9e15 { return format!("{}", f as i64); }
    n.to_string()
}
fn dump_compact(v: &Value) -> String {
    match v {
        Value::Null => "null".into(),
        Value::Bool(b) => b.to_string(),
        Value::Number(n) => num_str(n),
        Value::String(s) => dump_str(s),
        Value::Array(a) => format!("[{}]", a.iter().map(dump_compact).collect::<Vec<_>>().join(",")),
        Value::Object(o) => format!("{{{}}}", o.iter().map(|(k, x)| format!("{}:{}", dump_str(k), dump_compact(x))).collect::<Vec<_>>().join(",")),
    }
}
fn dump_indent2(v: &Value, level: usize) -> String {
    let pad = "  ".repeat(level);
    let pad2 = "  ".repeat(level + 1);
    match v {
        Value::Object(o) => {
            if o.is_empty() { return "{}".into(); }
            let items: Vec<String> = o.iter()
                .map(|(k, x)| format!("{}{}: {}", pad2, dump_str(k), dump_indent2(x, level + 1)))
                .collect();
            format!("{{\n{}\n{}}}", items.join(",\n"), pad)
        }
        Value::Array(a) => {
            if a.is_empty() { return "[]".into(); }
            let items: Vec<String> = a.iter()
                .map(|x| format!("{}{}", pad2, dump_indent2(x, level + 1)))
                .collect();
            format!("[\n{}\n{}]", items.join(",\n"), pad)
        }
        _ => dump_compact(v),
    }
}
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => num_str(n),
        Value::String(s) => s.clone(),
        _ => dump_compact(v),
    }
}
fn dct(v: &Value) -> Map<String, Value> {
    match v { Value::Object(o) => o.clone(), _ => Map::new() }
}
fn get(inp: &Map<String, Value>, keys: &[&str]) -> Value {
    for k in keys {
        if let Some(v) = inp.get(*k) { return v.clone(); }
    }
    Value::Null
}
fn normalize(v: &Value) -> Option<String> {
    let s = match v { Value::String(s) => s, _ => return None };
    let low = s.trim().to_lowercase();
    if ZH_ALIASES.contains(&low.as_str()) { return Some("zh".into()); }
    if EN_ALIASES.contains(&low.as_str()) { return Some("en".into()); }
    None
}
fn user_key(user: &Value) -> Option<String> {
    match user {
        Value::Null => None,
        Value::Object(o) => {
            let uid = get(o, &["id", "user_id", "effective_user_id"]);
            if uid.is_null() { None } else { Some(ss(&uid)) }
        }
        _ => Some(ss(user)),
    }
}
fn load_map(data: &Value, error_stage: &str) -> (Map<String, Value>, Value) {
    if error_stage == "os" || error_stage == "value" {
        return (Map::new(), json!([{"level": "warning", "message": "load user_lang failed"}]));
    }
    let mut mapping = Map::new();
    if let Value::Object(o) = data {
        for (k, v) in o {
            let lang = normalize(v).unwrap_or_else(|| DEFAULT_LANG.into());
            mapping.insert(ss(&Value::String(k.clone())), json!(lang));
        }
    }
    (mapping, json!([]))
}
fn save_calls(error_stage: &str) -> (Value, bool) {
    let mut calls = vec![
        json!({"call": "makedirs", "mode": "700"}),
        json!({"call": "mkstemp", "prefix": ".user-lang-"}),
        json!({"call": "write_json", "ensure_ascii": false, "indent": 2}),
    ];
    if error_stage == "os" {
        calls.push(json!({"call": "unlink_tmp"}));
        return (Value::Array(calls), false);
    }
    calls.push(json!({"call": "replace"}));
    calls.push(json!({"call": "chmod", "mode": "600"}));
    (Value::Array(calls), true)
}
fn get_lang(user: &Value, mapping: &Map<String, Value>) -> String {
    match user_key(user) {
        None => DEFAULT_LANG.into(),
        Some(k) => mapping.get(&k).map(|v| ss(v)).unwrap_or_else(|| DEFAULT_LANG.into()),
    }
}
fn set_lang(user: &Value, lang: &Value, mapping: &Map<String, Value>, error_stage: &str)
    -> (String, Map<String, Value>, Value, Value) {
    let normalized = normalize(lang).unwrap_or_else(|| DEFAULT_LANG.into());
    let mut new_mapping = mapping.clone();
    match user_key(user) {
        None => (normalized, new_mapping, json!([]),
                 json!([{"level": "warning", "message": "no user"}])),
        Some(k) => {
            new_mapping.insert(k, json!(normalized.clone()));
            let (calls, ok) = save_calls(error_stage);
            let logs = if ok { json!([]) } else {
                json!([{"level": "warning", "message": "save user_lang failed"}])
            };
            (normalized, new_mapping, calls, logs)
        }
    }
}
fn effective_user_id(context: &Value, update: &Value) -> Value {
    let upd = dct(update);
    if let Some(Value::Object(eu)) = upd.get("effective_user") {
        if let Some(id) = eu.get("id") {
            if !id.is_null() { return id.clone(); }
        }
    }
    for k in ["user_id", "effective_user_id"] {
        if let Some(v) = upd.get(k) {
            if !v.is_null() { return v.clone(); }
        }
    }
    let ctx = dct(context);
    if let Some(v) = ctx.get("user_id") {
        if !v.is_null() { return v.clone(); }
    }
    Value::Null
}
fn lang_of(context: &Value, update: &Value, mapping: &Map<String, Value>, error_stage: &str)
    -> (String, String) {
    if error_stage != "attribute" {
        let ctx = dct(context);
        if let Some(Value::Object(ud)) = ctx.get("user_data") {
            if let Some(lang) = ud.get("lang") {
                if let Some(cached) = normalize(lang) {
                    return (cached, "context".into());
                }
            }
        }
    }
    let uid = effective_user_id(context, update);
    if !uid.is_null() {
        if let Some(v) = mapping.get(&ss(&uid)) {
            return (ss(v), "mapping".into());
        }
    }
    (DEFAULT_LANG.into(), "default".into())
}
fn unicode_escape(s: &str) -> String {
    let mut out = String::new();
    for c in s.chars() {
        if (c as u32) < 0x80 { out.push(c); }
        else if (c as u32) <= 0xffff { out.push_str(&format!("\\u{:04x}", c as u32)); }
        else { out.push_str(&format!("\\U{:08x}", c as u32)); }
    }
    out
}
const MAX_WIDTH: usize = 1000;
const MAX_PRECISION: usize = 100;
// int(digits) if <= limit else None; safe on huge digit strings
// (no overflowing parse).
fn capped(digits: &str, limit: usize) -> Option<usize> {
    let d = digits.trim_start_matches('0');
    if d.is_empty() { return Some(0); }
    if d.len() > limit.to_string().len() { return None; }
    match d.parse::<usize>() {
        Ok(v) if v <= limit => Some(v),
        _ => None,
    }
}
// width <= MAX_WIDTH and precision <= MAX_PRECISION; over the cap is
// an invalid spec: (rendered, false), so the caller returns the
// original text with formatted=false, same as any bad spec.
fn apply_spec(rendered_in: &str, value: &Value, spec: &str) -> (String, bool) {
    let mut rendered = rendered_in.to_string();
    let chars: Vec<char> = spec.chars().collect();
    let mut i = 0usize;
    let mut fill = ' ';
    let mut align: Option<char> = None;
    if chars.len() >= 2 && "<>^=".contains(chars[1]) {
        fill = chars[0]; align = Some(chars[1]); i = 2;
    } else if i < chars.len() && "<>^=".contains(chars[i]) {
        align = Some(chars[i]); i += 1;
    }
    let mut sign = "";
    if i < chars.len() && "+- ".contains(chars[i]) {
        sign = if chars[i] == '+' { "+" } else { "" };
        i += 1;
    }
    if i < chars.len() && chars[i] == '#' { i += 1; }
    let mut zero = false;
    if i < chars.len() && chars[i] == '0' { zero = true; i += 1; }
    let mut width_s = String::new();
    while i < chars.len() && chars[i].is_ascii_digit() { width_s.push(chars[i]); i += 1; }
    let mut precision: Option<usize> = None;
    if i < chars.len() && chars[i] == '.' {
        i += 1;
        let mut p = String::new();
        while i < chars.len() && chars[i].is_ascii_digit() { p.push(chars[i]); i += 1; }
        if p.is_empty() { return (rendered, false); }
        match capped(&p, MAX_PRECISION) {
            Some(v) => precision = Some(v),
            None => return (rendered, false),
        }
    }
    let typ: String = chars[i..].iter().collect();
    if typ.chars().count() > 1 { return (rendered, false); }
    let width_val: Option<usize> = if width_s.is_empty() {
        None
    } else {
        match capped(&width_s, MAX_WIDTH) {
            Some(v) => Some(v),
            None => return (rendered, false),
        }
    };
    let is_num = matches!(value, Value::Number(_));
    let fval = match value { Value::Number(n) => n.as_f64().unwrap_or(0.0), _ => 0.0 };
    match typ.as_str() {
        "d" | "b" | "o" | "x" | "X" => {
            if !is_num { return (rendered, false); }
            let iv = fval as i64;
            rendered = match typ.as_str() {
                "d" => iv.to_string(),
                "b" => format!("{:b}", iv),
                "o" => format!("{:o}", iv),
                "x" => format!("{:x}", iv),
                _ => format!("{:X}", iv),
            };
            if sign == "+" && !rendered.starts_with('-') {
                rendered = format!("+{}", rendered);
            }
        }
        "f" | "F" | "e" | "E" | "g" | "G" | "%" => {
            if !is_num { return (rendered, false); }
            let prec = precision.unwrap_or(6);
            rendered = match typ.as_str() {
                "f" | "F" => format!("{:.*}", prec, fval),
                "e" => format!("{:.*e}", prec, fval),
                "E" => format!("{:.*E}", prec, fval),
                "g" | "G" => {
                    // Python %g: prec significant digits, strip trailing zeros
                    let s = if fval == 0.0 { "0".to_string() } else {
                        let exp = fval.abs().log10().floor() as i32;
                        if exp < -4 || exp >= prec as i32 {
                            let m = format!("{:.*e}", prec.saturating_sub(1), fval);
                            let (mant, ex) = m.split_once('e').unwrap();
                            let mant = mant.trim_end_matches('0').trim_end_matches('.');
                            let exn: i32 = ex.parse().unwrap_or(0);
                            format!("{}e{}{:02}", mant, if exn < 0 { "-" } else { "+" }, exn.abs())
                        } else {
                            let dec = (prec as i32 - 1 - exp).max(0) as usize;
                            let s = format!("{:.*}", dec, fval);
                            s.trim_end_matches('0').trim_end_matches('.').to_string()
                        }
                    };
                    if typ == "G" { s.to_uppercase() } else { s }
                }
                _ => format!("{:.*}%", prec, fval * 100.0),
            };
            if sign == "+" && !rendered.starts_with('-') {
                rendered = format!("+{}", rendered);
            }
        }
        "s" | "" => {
            if let Some(p) = precision {
                rendered = rendered.chars().take(p).collect();
            }
        }
        _ => return (rendered, false),
    }
    if let Some(w) = width_val {
        let len = rendered.chars().count();
        if len < w {
            let pad_len = w - len;
            let a = align.unwrap_or(if is_num || !typ.is_empty() { '>' } else { '<' });
            if zero && a == '>' && fill == ' ' {
                fill = '0';
                if rendered.starts_with('-') || rendered.starts_with('+') {
                    let (head, rest) = rendered.split_at(1);
                    return (format!("{}{}{}", head, fill.to_string().repeat(pad_len), rest), true);
                }
            }
            rendered = match a {
                '<' => format!("{}{}", rendered, fill.to_string().repeat(pad_len)),
                '>' => format!("{}{}", fill.to_string().repeat(pad_len), rendered),
                '^' => {
                    let left = pad_len / 2;
                    format!("{}{}{}", fill.to_string().repeat(left), rendered,
                            fill.to_string().repeat(pad_len - left))
                }
                _ => { // '='
                    if rendered.starts_with('-') || rendered.starts_with('+') {
                        let (head, rest) = rendered.split_at(1);
                        format!("{}{}{}", head, fill.to_string().repeat(pad_len), rest)
                    } else {
                        format!("{}{}", fill.to_string().repeat(pad_len), rendered)
                    }
                }
            };
        }
    }
    (rendered, true)
}
fn format_text(text: &str, kwargs: &Value) -> (String, bool) {
    let kw = match kwargs {
        Value::Object(o) if !o.is_empty() => o.clone(),
        _ => return (text.to_string(), true),
    };
    let args: Vec<Value> = match kw.get("_args") {
        Some(Value::Array(a)) => a.clone(),
        _ => vec![],
    };
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut out = String::new();
    let mut i = 0usize;
    let mut auto = 0usize;
    while i < n {
        let c = chars[i];
        if c == '{' {
            if i + 1 < n && chars[i + 1] == '{' {
                out.push('{');
                i += 2;
                continue;
            }
            let mut j = i + 1;
            let mut found = false;
            while j < n {
                if chars[j] == '}' { found = true; break; }
                j += 1;
            }
            if !found { return (text.to_string(), false); }
            let field: String = chars[i + 1..j].iter().collect();
            if field.contains('{') { return (text.to_string(), false); }
            let (mut name, spec) = match field.split_once(':') {
                Some((a, b)) => (a.to_string(), Some(b.to_string())),
                None => (field.clone(), None),
            };
            let mut conv: Option<String> = None;
            if let Some((a, b)) = name.clone().split_once('!') {
                name = a.to_string();
                conv = Some(b.to_string());
                if !["r", "s", "a"].contains(&b) { return (text.to_string(), false); }
            }
            let value: Value = if name.is_empty() {
                if auto >= args.len() { return (text.to_string(), false); }
                let v = args[auto].clone();
                auto += 1;
                v
            } else if name.chars().all(|c| c.is_ascii_digit()) {
                let idx: usize = name.parse().unwrap_or(usize::MAX);
                if idx >= args.len() { return (text.to_string(), false); }
                args[idx].clone()
            } else {
                match kw.get(&name) {
                    Some(v) => v.clone(),
                    None => return (text.to_string(), false),
                }
            };
            let mut rendered = match conv.as_deref() {
                Some("r") => format!("'{}'", ss(&value)),
                Some("a") => format!("'{}'", unicode_escape(&ss(&value))),
                _ => ss(&value),
            };
            if let Some(spec) = spec {
                let (r, ok) = apply_spec(&rendered, &value, &spec);
                if !ok { return (text.to_string(), false); }
                rendered = r;
            }
            out.push_str(&rendered);
            i = j + 1;
        } else if c == '}' {
            if i + 1 < n && chars[i + 1] == '}' {
                out.push('}');
                i += 2;
                continue;
            }
            return (text.to_string(), false);
        } else {
            out.push(c);
            i += 1;
        }
    }
    (out, true)
}
fn translate(lang: &Value, key: &Value, kwargs: &Value, strings: &Value)
    -> (String, String, bool, String) {
    let table = match strings {
        Value::Object(o) if !o.is_empty() => o.clone(),
        _ => strings_table(),
    };
    let normalized = normalize(lang).unwrap_or_else(|| DEFAULT_LANG.into());
    let key_s = ss(key);
    let entry = match table.get(&key_s) {
        Some(Value::Object(o)) => o.clone(),
        _ => return (key_s, normalized, false, "missing_key".into()),
    };
    let mut source = normalized.clone();
    let mut text = match entry.get(&normalized) {
        Some(Value::String(s)) => Some(s.clone()),
        _ => None,
    };
    if text.is_none() {
        source = DEFAULT_LANG.into();
        text = match entry.get(DEFAULT_LANG) {
            Some(Value::String(s)) => Some(s.clone()),
            _ => None,
        };
    }
    let text = match text {
        Some(t) => t,
        None => return (key_s, normalized, false, "missing_zh".into()),
    };
    if let Value::Object(o) = kwargs {
        if !o.is_empty() {
            let (result, ok) = format_text(&text, kwargs);
            return (result, normalized, ok, source);
        }
    }
    (text, normalized, true, source)
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    let error_stage = ss(inp.get("error_stage").unwrap_or(&Value::Null));
    let r = match op {
        "i18n_constants" => {
            let table = strings_table();
            json!({"ok": true, "version": VERSION, "languages": ["zh", "en"],
                   "default_lang": DEFAULT_LANG, "lang_file": LANG_FILE,
                   "string_count": table.len(),
                   "raw_entry_count": raw_entries().len(),
                   "zh_aliases": ZH_ALIASES, "en_aliases": EN_ALIASES})
        }
        "i18n_strings_table" => {
            let raw = raw_entries();
            let table = strings_table();
            let mut dup: Vec<String> = vec![];
            let mut seen: Vec<String> = vec![];
            for (k, _, _) in &raw {
                if seen.contains(k) && !dup.contains(k) { dup.push(k.clone()); }
                if !seen.contains(k) { seen.push(k.clone()); }
            }
            let menu: Vec<i64> = table.keys()
                .filter(|k| k.starts_with("menu."))
                .filter_map(|k| k[5..].parse::<i64>().ok())
                .collect();
            let missing: Vec<i64> = (1..56).filter(|n| !menu.contains(n)).collect();
            json!({"ok": true, "count": table.len(), "raw_entry_count": raw.len(),
                   "keys": table.keys().collect::<Vec<_>>(),
                   "strings": Value::Object(table),
                   "duplicates": dup, "menu_missing": missing})
        }
        "normalize_lang" => {
            let lang = normalize(&get(inp, &["value", "lang"]));
            json!({"ok": true, "lang": lang, "normalized": lang.is_some()})
        }
        "lang_file_path" => {
            let mut data_dir = ss(&get(inp, &["data_dir", "dir"]));
            let home = ss(inp.get("home").unwrap_or(&Value::Null));
            if data_dir == "~" && !home.is_empty() {
                data_dir = home.clone();
            } else if data_dir.starts_with("~/") && !home.is_empty() {
                data_dir = format!("{}{}", home.trim_end_matches('/'), &data_dir[1..]);
            }
            let path = if data_dir.is_empty() {
                LANG_FILE.to_string()
            } else if data_dir.ends_with('/') {
                format!("{}{}", data_dir, LANG_FILE)
            } else {
                format!("{}/{}", data_dir, LANG_FILE)
            };
            json!({"ok": true, "path": path, "file": LANG_FILE})
        }
        "load_lang_map" => {
            let (mapping, logs) = load_map(
                inp.get("data").unwrap_or(&Value::Null), &error_stage);
            json!({"ok": true, "mapping": Value::Object(mapping), "logs": logs})
        }
        "save_lang_map" => {
            let mapping = match inp.get("mapping") {
                Some(Value::Object(o)) => Value::Object(o.clone()),
                _ => json!({}),
            };
            let (calls, ok) = save_calls(&error_stage);
            json!({"ok": ok, "mapping": mapping.clone(),
                   "text": dump_indent2(&mapping, 0), "calls": calls,
                   "logs": if ok { json!([]) } else {
                       json!([{"level": "warning", "message": "save user_lang failed"}]) }})
        }
        "get_user_lang" => {
            let mapping = dct(inp.get("mapping").unwrap_or(&Value::Null));
            let user = get(inp, &["user", "user_id"]);
            json!({"ok": true, "lang": get_lang(&user, &mapping),
                   "user_key": user_key(&user)})
        }
        "set_user_lang" => {
            let mapping = dct(inp.get("mapping").unwrap_or(&Value::Null));
            let user = get(inp, &["user", "user_id"]);
            let (lang, new_mapping, calls, logs) = set_lang(
                &user, &get(inp, &["lang", "value"]), &mapping, &error_stage);
            json!({"ok": true, "lang": lang, "mapping": Value::Object(new_mapping),
                   "calls": calls, "logs": logs})
        }
        "toggle_user_lang" => {
            let mapping = dct(inp.get("mapping").unwrap_or(&Value::Null));
            let user = get(inp, &["user", "user_id"]);
            let current = get_lang(&user, &mapping);
            let target = if current == "zh" { "en" } else { "zh" };
            let (lang, new_mapping, calls, logs) = set_lang(
                &user, &json!(target), &mapping, &error_stage);
            json!({"ok": true, "lang": lang, "previous": current,
                   "mapping": Value::Object(new_mapping),
                   "calls": calls, "logs": logs})
        }
        "lang_of" => {
            let mapping = dct(inp.get("mapping").unwrap_or(&Value::Null));
            let (lang, source) = lang_of(
                inp.get("context").unwrap_or(&Value::Null),
                inp.get("update").unwrap_or(&Value::Null), &mapping, &error_stage);
            json!({"ok": true, "lang": lang, "source": source})
        }
        "set_context_lang" => {
            let mut context = dct(inp.get("context").unwrap_or(&Value::Null));
            let lang = normalize(&get(inp, &["lang", "value"]))
                .unwrap_or_else(|| DEFAULT_LANG.into());
            if error_stage != "attribute" {
                let mut user_data = match context.get("user_data") {
                    Some(Value::Object(o)) => o.clone(),
                    _ => Map::new(),
                };
                user_data.insert("lang".into(), json!(lang.clone()));
                context.insert("user_data".into(), Value::Object(user_data));
            }
            json!({"ok": true, "lang": lang, "context": Value::Object(context),
                   "logs": []})
        }
        "translate_text" => {
            let (text, lang, formatted, source) = translate(
                &get(inp, &["lang", "value"]),
                inp.get("key").unwrap_or(&Value::Null),
                inp.get("kwargs").unwrap_or(&Value::Null),
                inp.get("strings").unwrap_or(&Value::Null));
            json!({"ok": true, "text": text, "lang": lang,
                   "formatted": formatted, "source": source})
        }
        "translate_update" => {
            let mapping = dct(inp.get("mapping").unwrap_or(&Value::Null));
            let (lang, source) = lang_of(
                inp.get("context").unwrap_or(&Value::Null),
                inp.get("update").unwrap_or(&Value::Null), &mapping, &error_stage);
            let (text, _l, formatted, text_source) = translate(
                &json!(lang.clone()),
                inp.get("key").unwrap_or(&Value::Null),
                inp.get("kwargs").unwrap_or(&Value::Null),
                inp.get("strings").unwrap_or(&Value::Null));
            json!({"ok": true, "text": text, "lang": lang, "source": source,
                   "formatted": formatted, "text_source": text_source})
        }
        "menu_label" => {
            let key = get(inp, &["key", "menu_key", "number"]);
            let full_key = format!("menu.{}", ss(&key));
            let (text, lang, formatted, source) = translate(
                &get(inp, &["lang", "value"]), &json!(full_key.clone()),
                inp.get("kwargs").unwrap_or(&Value::Null),
                inp.get("strings").unwrap_or(&Value::Null));
            json!({"ok": true, "text": text, "lang": lang, "key": full_key,
                   "formatted": formatted, "source": source})
        }
        _ => return None,
    };
    Some(r)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn table_shape() {
        let table = strings_table();
        assert_eq!(table.len(), 534);
        assert_eq!(raw_entries().len(), 535);
        assert!(table.contains_key("menu.55"));
        assert!(!table.contains_key("menu.13"));
        assert_eq!(table["changeip.confirm"]["zh"],
                   json!("确认更换 {name} 的 IP 吗？旧 IP 将释放。"));
    }
    #[test]
    fn normalize_aliases() {
        assert_eq!(normalize(&json!(" ZH-CN ")), Some("zh".into()));
        assert_eq!(normalize(&json!("中文")), Some("zh".into()));
        assert_eq!(normalize(&json!("English")), Some("en".into()));
        assert_eq!(normalize(&json!("fr")), None);
        assert_eq!(normalize(&json!(42)), None);
    }
    #[test]
    fn translate_fallback() {
        let (text, _, _, source) = translate(&json!("en"), &json!("welcome"),
            &json!({"name": "Vega"}), &Value::Null);
        assert!(text.contains("Vega"));
        assert_eq!(source, "en");
        let (text, _, formatted, _) = translate(&json!("zh"), &json!("nope.key"),
            &Value::Null, &Value::Null);
        assert_eq!(text, "nope.key");
        assert!(!formatted);
    }
    #[test]
    fn format_errors() {
        let (r, ok) = format_text("hi {name}", &json!({"other": 1}));
        assert_eq!(r, "hi {name}");
        assert!(!ok);
        let (r, ok) = format_text("{{x}} {0:>5}", &json!({"_args": ["ab"]}));
        assert!(ok);
        assert_eq!(r, "{x}    ab");
    }
    #[test]
    fn format_limits() {
        // Over-cap width/precision: invalid spec, original text back.
        for tpl in ["{x:20000000}", "{x:1001}", "{x:.20000000f}",
                    "{x:.101f}", "{x:99999999999999999999}",
                    "{x:.99999999999999999999f}", "{x:0001001}"] {
            let (r, ok) = format_text(tpl, &json!({"x": 3.14159}));
            assert_eq!(r, tpl, "{}", tpl);
            assert!(!ok, "{}", tpl);
        }
        // Boundary values still format.
        let (r, ok) = format_text("{x:1000}", &json!({"x": "ab"}));
        assert!(ok);
        assert_eq!(r.chars().count(), 1000);
        let (r, ok) = format_text("{x:.100f}", &json!({"x": 3.14159}));
        assert!(ok);
        assert_eq!(r.chars().count(), 102);
        let (r, ok) = format_text("{x:.000100f}", &json!({"x": 3.14159}));
        assert!(ok);
        assert_eq!(r.chars().count(), 102);
    }
}

fn main() {
    let mut buf = String::new();
    let mut limited = std::io::stdin().take(1024 * 1024 + 1);
    let _ = limited.read_to_string(&mut buf);
    let fail = |code: &str, msg: &str| -> ! {
        println!("{}", json!({"ok":false,"error":{"code":code,"message":msg}}));
        std::process::exit(1);
    };
    if buf.len() > 1024 * 1024 {
        fail("bad_input", "input exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    let obj = match &req {
        Value::Object(o) => o.clone(),
        _ => fail("bad_input", "request must be an object"),
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(obj.get("op").unwrap_or(&Value::Null));
    let input = match obj.get("input") {
        Some(Value::Object(o)) => o.clone(),
        Some(_) => fail("bad_input", "input must be an object"),
        None => Map::new(),
    };
    match dispatch(&op, &input) {
        Some(result) => println!("{}", json!({"schema_version":1,"op":op,"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}
