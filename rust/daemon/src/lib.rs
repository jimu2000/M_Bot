//! M.Bot long-lived Rust decision daemon (batch 6, std-only).
//!
//! Protocol: NDJSON over stdin/stdout, one request line -> one response
//! line, reusing the existing op envelope plus `module` (the exec cores
//! get the module from which binary was spawned; a multiplexing daemon
//! must be told) and an optional `id` echoed verbatim so the bridge can
//! detect stream desync:
//!
//!   -> {"schema_version":1,"module":"batch112","op":"parse_config_bool",
//!       "input":{"value":"yes"},"id":7}
//!   <- {"schema_version":1,"module":"batch112","op":"parse_config_bool",
//!       "ok":true,"result":{"ok":true,"value":true},"id":7}
//!   <- {"schema_version":1,"module":...,"op":...,"ok":false,
//!       "error":{"code":"unsupported_op","message":"..."},"id":7}
//!
//! Only the five wired pure ops are embedded (rust_bridge `_WIRING`
//! wired=True): batch112 parse_config_bool / parse_chat_value /
//! clean_config_value and batch114 normalize_lang / translate_text.
//! Semantics mirror the exec cores in rust/batch112-core and
//! rust/batch114-core exactly, so daemon and exec are interchangeable
//! and the bridge validation (`_validate`/`_semantic_ok`) is unchanged.
//! Anything else is refused with `unsupported_op`; the bridge then falls
//! back to exec, and Python remains the final fallback. The daemon
//! never performs side effects: it only returns plain-data decisions.
//!
//! Internal ops (module `_daemon`, never reachable via dispatch):
//! `ping` (handshake: protocol + embedded op list) and `shutdown`
//! (answer, then exit 0). Bad lines get an error envelope and the
//! daemon keeps serving; EOF on stdin exits 0.

pub mod json;

use json::Json;
use std::sync::OnceLock;

pub const PROTOCOL: i64 = 1;
pub const DAEMON_NAME: &str = "mbot-daemon";
/// (module, op) pairs embedded in the daemon; keep in sync with
/// rust_bridge `_WIRING` wired=True entries.
pub const OPS: [(&str, &str); 5] = [
    ("batch112", "parse_config_bool"),
    ("batch112", "parse_chat_value"),
    ("batch112", "clean_config_value"),
    ("batch114", "normalize_lang"),
    ("batch114", "translate_text"),
];

const DEFAULT_LANG: &str = "zh";
const ZH_ALIASES: [&str; 6] = ["zh", "zh-cn", "zh-tw", "zh-hans", "chinese", "中文"];
const EN_ALIASES: [&str; 4] = ["en", "en-us", "en-gb", "english"];
// Single source of truth: the same table batch114-core embeds. Parsed
// once, lazily, on first translate_text (OnceLock), not per request
// like the exec core (which re-parses on every process start).
const STRINGS_JSON: &str = include_str!("../../batch114-core/strings_table.json");

fn strings_table() -> &'static Vec<(String, String, String)> {
    static TABLE: OnceLock<Vec<(String, String, String)>> = OnceLock::new();
    TABLE.get_or_init(|| {
        let mut out = Vec::new();
        if let Ok(Json::Arr(rows)) = json::parse(STRINGS_JSON) {
            for r in &rows {
                if let Json::Arr(c) = r {
                    if c.len() >= 3 {
                        out.push((json::ss(&c[0]), json::ss(&c[1]), json::ss(&c[2])));
                    }
                }
            }
        }
        out
    })
}

fn obj(pairs: Vec<(&str, Json)>) -> Json {
    Json::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}

fn get(inp: &Json, keys: &[&str]) -> Json {
    for k in keys {
        if let Some(v) = inp.get(k) {
            return v.clone();
        }
    }
    Json::Null
}

// ---- batch112 ops (mirror rust/batch112-core/src/main.rs) ----

fn parse_bool(v: &Json) -> bool {
    match v {
        Json::Bool(b) => *b,
        Json::Int(_) | Json::UInt(_) | Json::Float(_) => {
            v.as_f64().map(|f| f != 0.0).unwrap_or(false)
        }
        _ => ["true", "1", "yes", "on"].contains(&json::ss(v).trim().to_lowercase().as_str()),
    }
}

fn parse_chat(v: &Json) -> Json {
    match v {
        Json::Bool(_) => Json::Str(json::ss(v)),
        Json::Int(i) => Json::Int(*i),
        Json::UInt(u) => {
            if *u <= i64::MAX as u64 {
                Json::Int(*u as i64)
            } else {
                Json::UInt(*u)
            }
        }
        Json::Float(f) => {
            if f.fract() == 0.0 {
                // saturating cast, exactly like batch112-core
                // (1e20 -> i64::MAX); bridge only sends strings here
                Json::Int(*f as i64)
            } else {
                Json::Str(json::ss(v).trim().to_string())
            }
        }
        _ => {
            let s = json::ss(v).trim().to_string();
            let t = s.strip_prefix(['+', '-']).unwrap_or(&s);
            if !t.is_empty() && t.chars().all(|c| c.is_ascii_digit()) {
                if let Ok(i) = s.parse::<i64>() {
                    return Json::Int(i);
                }
            }
            Json::Str(s)
        }
    }
}

fn clean(v: &Json) -> String {
    json::ss(v).replace(['\r', '\n'], "").trim().to_string()
}

// ---- batch114 ops (mirror rust/batch114-core/src/main.rs) ----

fn normalize(v: &Json) -> Option<String> {
    let s = match v {
        Json::Str(s) => s,
        _ => return None,
    };
    let low = s.trim().to_lowercase();
    if ZH_ALIASES.contains(&low.as_str()) {
        return Some("zh".into());
    }
    if EN_ALIASES.contains(&low.as_str()) {
        return Some("en".into());
    }
    None
}

fn unicode_escape(s: &str) -> String {
    let mut out = String::new();
    for c in s.chars() {
        if (c as u32) < 0x80 {
            out.push(c);
        } else if (c as u32) <= 0xffff {
            out.push_str(&format!("\\u{:04x}", c as u32));
        } else {
            out.push_str(&format!("\\U{:08x}", c as u32));
        }
    }
    out
}

const MAX_WIDTH: usize = 1000;
const MAX_PRECISION: usize = 100;

fn capped(digits: &str, limit: usize) -> Option<usize> {
    let d = digits.trim_start_matches('0');
    if d.is_empty() {
        return Some(0);
    }
    if d.len() > limit.to_string().len() {
        return None;
    }
    match d.parse::<usize>() {
        Ok(v) if v <= limit => Some(v),
        _ => None,
    }
}

/// Python format-spec subset, identical to batch114-core `apply_spec`
/// (width/precision caps included: over-cap is an invalid spec).
fn apply_spec(rendered_in: &str, value: &Json, spec: &str) -> (String, bool) {
    let mut rendered = rendered_in.to_string();
    let chars: Vec<char> = spec.chars().collect();
    let mut i = 0usize;
    let mut fill = ' ';
    let mut align: Option<char> = None;
    if chars.len() >= 2 && "<>^=".contains(chars[1]) {
        fill = chars[0];
        align = Some(chars[1]);
        i = 2;
    } else if i < chars.len() && "<>^=".contains(chars[i]) {
        align = Some(chars[i]);
        i += 1;
    }
    let mut sign = "";
    if i < chars.len() && "+- ".contains(chars[i]) {
        sign = if chars[i] == '+' { "+" } else { "" };
        i += 1;
    }
    if i < chars.len() && chars[i] == '#' {
        i += 1;
    }
    let mut zero = false;
    if i < chars.len() && chars[i] == '0' {
        zero = true;
        i += 1;
    }
    let mut width_s = String::new();
    while i < chars.len() && chars[i].is_ascii_digit() {
        width_s.push(chars[i]);
        i += 1;
    }
    let mut precision: Option<usize> = None;
    if i < chars.len() && chars[i] == '.' {
        i += 1;
        let mut p = String::new();
        while i < chars.len() && chars[i].is_ascii_digit() {
            p.push(chars[i]);
            i += 1;
        }
        if p.is_empty() {
            return (rendered, false);
        }
        match capped(&p, MAX_PRECISION) {
            Some(v) => precision = Some(v),
            None => return (rendered, false),
        }
    }
    let typ: String = chars[i..].iter().collect();
    if typ.chars().count() > 1 {
        return (rendered, false);
    }
    let width_val: Option<usize> = if width_s.is_empty() {
        None
    } else {
        match capped(&width_s, MAX_WIDTH) {
            Some(v) => Some(v),
            None => return (rendered, false),
        }
    };
    let is_num = value.is_number();
    let fval = value.as_f64().unwrap_or(0.0);
    match typ.as_str() {
        "d" | "b" | "o" | "x" | "X" => {
            if !is_num {
                return (rendered, false);
            }
            let iv = fval as i64;
            rendered = match typ.as_str() {
                "d" => iv.to_string(),
                "b" => format!("{iv:b}"),
                "o" => format!("{iv:o}"),
                "x" => format!("{iv:x}"),
                _ => format!("{iv:X}"),
            };
            if sign == "+" && !rendered.starts_with('-') {
                rendered = format!("+{rendered}");
            }
        }
        "f" | "F" | "e" | "E" | "g" | "G" | "%" => {
            if !is_num {
                return (rendered, false);
            }
            let prec = precision.unwrap_or(6);
            rendered = match typ.as_str() {
                "f" | "F" => format!("{fval:.prec$}"),
                "e" => format!("{fval:.prec$e}"),
                "E" => format!("{fval:.prec$E}"),
                "g" | "G" => {
                    let s = if fval == 0.0 {
                        "0".to_string()
                    } else {
                        let exp = fval.abs().log10().floor() as i32;
                        if exp < -4 || exp >= prec as i32 {
                            let m = format!("{:.*e}", prec.saturating_sub(1), fval);
                            let (mant, ex) = m.split_once('e').unwrap();
                            let mant = mant.trim_end_matches('0').trim_end_matches('.');
                            let exn: i32 = ex.parse().unwrap_or(0);
                            format!(
                                "{}e{}{:02}",
                                mant,
                                if exn < 0 { "-" } else { "+" },
                                exn.abs()
                            )
                        } else {
                            let dec = (prec as i32 - 1 - exp).max(0) as usize;
                            let s = format!("{fval:.dec$}");
                            s.trim_end_matches('0').trim_end_matches('.').to_string()
                        }
                    };
                    if typ == "G" {
                        s.to_uppercase()
                    } else {
                        s
                    }
                }
                _ => format!("{:.*}%", prec, fval * 100.0),
            };
            if sign == "+" && !rendered.starts_with('-') {
                rendered = format!("+{rendered}");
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
                    return (
                        format!("{head}{}{rest}", fill.to_string().repeat(pad_len)),
                        true,
                    );
                }
            }
            rendered = match a {
                '<' => format!("{rendered}{}", fill.to_string().repeat(pad_len)),
                '>' => format!("{}{rendered}", fill.to_string().repeat(pad_len)),
                '^' => {
                    let left = pad_len / 2;
                    format!(
                        "{}{rendered}{}",
                        fill.to_string().repeat(left),
                        fill.to_string().repeat(pad_len - left)
                    )
                }
                _ => {
                    if rendered.starts_with('-') || rendered.starts_with('+') {
                        let (head, rest) = rendered.split_at(1);
                        format!("{head}{}{rest}", fill.to_string().repeat(pad_len))
                    } else {
                        format!("{}{rendered}", fill.to_string().repeat(pad_len))
                    }
                }
            };
        }
    }
    (rendered, true)
}

/// Identical to batch114-core `format_text`.
fn format_text(text: &str, kwargs: &Json) -> (String, bool) {
    let kw = match kwargs {
        Json::Obj(pairs) if !pairs.is_empty() => kwargs.clone(),
        _ => return (text.to_string(), true),
    };
    let args: Vec<Json> = match kw.get("_args") {
        Some(Json::Arr(a)) => a.clone(),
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
                if chars[j] == '}' {
                    found = true;
                    break;
                }
                j += 1;
            }
            if !found {
                return (text.to_string(), false);
            }
            let field: String = chars[i + 1..j].iter().collect();
            if field.contains('{') {
                return (text.to_string(), false);
            }
            let (mut name, spec) = match field.split_once(':') {
                Some((a, b)) => (a.to_string(), Some(b.to_string())),
                None => (field.clone(), None),
            };
            let mut conv: Option<String> = None;
            if let Some((a, b)) = name.clone().split_once('!') {
                name = a.to_string();
                conv = Some(b.to_string());
                if !["r", "s", "a"].contains(&b) {
                    return (text.to_string(), false);
                }
            }
            let value: Json = if name.is_empty() {
                if auto >= args.len() {
                    return (text.to_string(), false);
                }
                let v = args[auto].clone();
                auto += 1;
                v
            } else if name.chars().all(|c| c.is_ascii_digit()) {
                let idx: usize = name.parse().unwrap_or(usize::MAX);
                if idx >= args.len() {
                    return (text.to_string(), false);
                }
                args[idx].clone()
            } else {
                match kw.get(&name) {
                    Some(v) => v.clone(),
                    None => return (text.to_string(), false),
                }
            };
            let mut rendered = match conv.as_deref() {
                Some("r") => format!("'{}'", json::ss(&value)),
                Some("a") => format!("'{}'", unicode_escape(&json::ss(&value))),
                _ => json::ss(&value),
            };
            if let Some(spec) = spec {
                let (r, ok) = apply_spec(&rendered, &value, &spec);
                if !ok {
                    return (text.to_string(), false);
                }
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

/// Identical to batch114-core `translate`, except the embedded table is
/// parsed once. `strings` override (non-empty object) still honored.
fn translate(
    lang: &Json,
    key: &Json,
    kwargs: &Json,
    strings: &Json,
) -> (String, String, bool, String) {
    let normalized = normalize(lang).unwrap_or_else(|| DEFAULT_LANG.into());
    let key_s = json::ss(key);
    // entry: (zh, en), each possibly missing in the override shape
    let entry: Option<(Option<String>, Option<String>)> = match strings {
        Json::Obj(pairs) if !pairs.is_empty() => match strings.get(&key_s) {
            Some(e @ Json::Obj(_)) => Some((
                e.get("zh").and_then(|v| v.as_str()).map(|s| s.to_string()),
                e.get("en").and_then(|v| v.as_str()).map(|s| s.to_string()),
            )),
            _ => None,
        },
        _ => strings_table()
            .iter()
            .find(|(k, _, _)| k == &key_s)
            .map(|(_, zh, en)| (Some(zh.clone()), Some(en.clone()))),
    };
    let (zh, en) = match entry {
        Some(e) => e,
        None => return (key_s, normalized, false, "missing_key".into()),
    };
    let mut source = normalized.clone();
    let mut text = if normalized == "en" { en } else { zh.clone() };
    if text.is_none() {
        source = DEFAULT_LANG.into();
        text = zh;
    }
    let text = match text {
        Some(t) => t,
        None => return (key_s, normalized, false, "missing_zh".into()),
    };
    if let Json::Obj(pairs) = kwargs {
        if !pairs.is_empty() {
            let (result, ok) = format_text(&text, kwargs);
            return (result, normalized, ok, source);
        }
    }
    (text, normalized, true, source)
}

fn dispatch(module: &str, op: &str, inp: &Json) -> Option<Json> {
    match (module, op) {
        ("batch112", "parse_config_bool") => Some(obj(vec![
            ("ok", Json::Bool(true)),
            (
                "value",
                Json::Bool(parse_bool(&get(inp, &["value", "text"]))),
            ),
        ])),
        ("batch112", "parse_chat_value") => Some(obj(vec![
            ("ok", Json::Bool(true)),
            ("value", parse_chat(&get(inp, &["value", "text"]))),
        ])),
        ("batch112", "clean_config_value") => Some(obj(vec![
            ("ok", Json::Bool(true)),
            ("value", Json::Str(clean(&get(inp, &["value", "text"])))),
        ])),
        ("batch114", "normalize_lang") => {
            let lang = normalize(&get(inp, &["value", "lang"]));
            Some(obj(vec![
                ("ok", Json::Bool(true)),
                (
                    "lang",
                    match &lang {
                        Some(s) => Json::Str(s.clone()),
                        None => Json::Null,
                    },
                ),
                ("normalized", Json::Bool(lang.is_some())),
            ]))
        }
        ("batch114", "translate_text") => {
            let null = Json::Null;
            let (text, lang, formatted, source) = translate(
                &get(inp, &["lang", "value"]),
                inp.get("key").unwrap_or(&null),
                inp.get("kwargs").unwrap_or(&null),
                inp.get("strings").unwrap_or(&null),
            );
            Some(obj(vec![
                ("ok", Json::Bool(true)),
                ("text", Json::Str(text)),
                ("lang", Json::Str(lang)),
                ("formatted", Json::Bool(formatted)),
                ("source", Json::Str(source)),
            ]))
        }
        _ => None,
    }
}

fn ok_envelope(module: &Json, op: &Json, id: &Json, result: Json) -> String {
    json::to_string(&obj(vec![
        ("schema_version", Json::Int(PROTOCOL)),
        ("module", module.clone()),
        ("op", op.clone()),
        ("ok", Json::Bool(true)),
        ("result", result),
        ("id", id.clone()),
    ]))
}

fn err_envelope(module: &Json, op: &Json, id: &Json, code: &str, message: &str) -> String {
    json::to_string(&obj(vec![
        ("schema_version", Json::Int(PROTOCOL)),
        ("module", module.clone()),
        ("op", op.clone()),
        ("ok", Json::Bool(false)),
        (
            "error",
            obj(vec![
                ("code", Json::Str(code.into())),
                ("message", Json::Str(message.into())),
            ]),
        ),
        ("id", id.clone()),
    ]))
}

/// Handle one request line. Always returns exactly one response line
/// (no trailing newline) plus whether the daemon should exit after
/// answering (`_daemon/shutdown`). Never panics on bad input.
pub fn handle_line(line: &str) -> (String, bool) {
    let null = Json::Null;
    let req = match json::parse(line) {
        Ok(v) => v,
        Err(e) => return (err_envelope(&null, &null, &null, "bad_json", &e), false),
    };
    if !matches!(req, Json::Obj(_)) {
        return (
            err_envelope(
                &null,
                &null,
                &null,
                "bad_input",
                "request must be an object",
            ),
            false,
        );
    }
    let module = req.get("module").cloned().unwrap_or(Json::Null);
    let op = req.get("op").cloned().unwrap_or(Json::Null);
    let id = req.get("id").cloned().unwrap_or(Json::Null);
    if !matches!(id, Json::Null | Json::Int(_) | Json::UInt(_) | Json::Str(_)) {
        return (
            err_envelope(&module, &op, &null, "bad_id", "id must be int or string"),
            false,
        );
    }
    // strict int 1, same as the bridge response check (no 1.0 / "1")
    if req.get("schema_version") != Some(&Json::Int(1)) {
        return (
            err_envelope(
                &module,
                &op,
                &id,
                "bad_schema_version",
                "schema_version must be 1",
            ),
            false,
        );
    }
    let (module_s, op_s) = match (module.as_str(), op.as_str()) {
        (Some(m), Some(o)) => (m.to_string(), o.to_string()),
        _ => {
            return (
                err_envelope(&module, &op, &id, "bad_input", "module/op must be strings"),
                false,
            )
        }
    };
    let input = match req.get("input") {
        Some(v @ Json::Obj(_)) => v.clone(),
        Some(_) => {
            return (
                err_envelope(&module, &op, &id, "bad_input", "input must be an object"),
                false,
            )
        }
        None => Json::Obj(vec![]),
    };
    if module_s == "_daemon" {
        return match op_s.as_str() {
            "ping" => (
                ok_envelope(
                    &module,
                    &op,
                    &id,
                    obj(vec![
                        ("ok", Json::Bool(true)),
                        ("daemon", Json::Str(DAEMON_NAME.into())),
                        ("protocol", Json::Int(PROTOCOL)),
                        (
                            "ops",
                            Json::Arr(
                                OPS.iter()
                                    .map(|(m, o)| Json::Str(format!("{m}/{o}")))
                                    .collect(),
                            ),
                        ),
                    ]),
                ),
                false,
            ),
            "shutdown" => (
                ok_envelope(&module, &op, &id, obj(vec![("ok", Json::Bool(true))])),
                true,
            ),
            _ => (
                err_envelope(&module, &op, &id, "unsupported_op", "unknown _daemon op"),
                false,
            ),
        };
    }
    match dispatch(&module_s, &op_s, &input) {
        Some(result) => (ok_envelope(&module, &op, &id, result), false),
        None => (
            err_envelope(
                &module,
                &op,
                &id,
                "unsupported_op",
                "op not embedded in daemon; fall back to exec",
            ),
            false,
        ),
    }
}

/// Error line for a request that exceeded the line cap (main loop).
pub fn line_too_large() -> String {
    err_envelope(
        &Json::Null,
        &Json::Null,
        &Json::Null,
        "line_too_large",
        "request line exceeds cap",
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn call(line: &str) -> Json {
        let (resp, _) = handle_line(line);
        json::parse(&resp).unwrap()
    }

    #[test]
    fn ping_and_shutdown() {
        let r = call(r#"{"schema_version":1,"module":"_daemon","op":"ping","input":{},"id":1}"#);
        assert_eq!(r.get("ok"), Some(&Json::Bool(true)));
        assert_eq!(r.get("id"), Some(&Json::Int(1)));
        let ops = r.get("result").unwrap().get("ops").unwrap();
        assert_eq!(
            ops,
            &Json::Arr(
                OPS.iter()
                    .map(|(m, o)| Json::Str(format!("{m}/{o}")))
                    .collect()
            )
        );
        let (_, exit) =
            handle_line(r#"{"schema_version":1,"module":"_daemon","op":"shutdown","input":{}}"#);
        assert!(exit);
    }

    #[test]
    fn wired_ops() {
        let r = call(
            r#"{"schema_version":1,"module":"batch112","op":"parse_config_bool","input":{"value":" YES "},"id":"a"}"#,
        );
        assert_eq!(
            r.get("result").unwrap().get("value"),
            Some(&Json::Bool(true))
        );
        assert_eq!(r.get("id"), Some(&Json::Str("a".into())));
        let r = call(
            r#"{"schema_version":1,"module":"batch112","op":"parse_chat_value","input":{"value":"-1001234567890123"}}"#,
        );
        assert_eq!(
            r.get("result").unwrap().get("value"),
            Some(&Json::Int(-1001234567890123))
        );
        let r = call(
            r#"{"schema_version":1,"module":"batch112","op":"clean_config_value","input":{"value":" a\r\nb "}}"#,
        );
        assert_eq!(
            r.get("result").unwrap().get("value"),
            Some(&Json::Str("ab".into()))
        );
        let r = call(
            r#"{"schema_version":1,"module":"batch114","op":"normalize_lang","input":{"value":"中文"}}"#,
        );
        assert_eq!(
            r.get("result").unwrap().get("lang"),
            Some(&Json::Str("zh".into()))
        );
        let r = call(
            r#"{"schema_version":1,"module":"batch114","op":"normalize_lang","input":{"value":"fr"}}"#,
        );
        assert_eq!(r.get("result").unwrap().get("lang"), Some(&Json::Null));
        assert_eq!(
            r.get("result").unwrap().get("normalized"),
            Some(&Json::Bool(false))
        );
    }

    #[test]
    fn translate_embedded_table() {
        assert!(strings_table().len() > 400);
        let r = call(
            r#"{"schema_version":1,"module":"batch114","op":"translate_text","input":{"lang":"en","key":"welcome","kwargs":{"count":37}}}"#,
        );
        let res = r.get("result").unwrap();
        assert!(res
            .get("text")
            .unwrap()
            .as_str()
            .unwrap()
            .contains("37 features"));
        assert_eq!(res.get("formatted"), Some(&Json::Bool(true)));
        assert_eq!(res.get("source"), Some(&Json::Str("en".into())));
        let r = call(
            r#"{"schema_version":1,"module":"batch114","op":"translate_text","input":{"lang":"en","key":"nope.key","kwargs":{}}}"#,
        );
        let res = r.get("result").unwrap();
        assert_eq!(res.get("text"), Some(&Json::Str("nope.key".into())));
        assert_eq!(res.get("source"), Some(&Json::Str("missing_key".into())));
        assert_eq!(res.get("formatted"), Some(&Json::Bool(false)));
    }

    #[test]
    fn errors_keep_serving_shape() {
        for (line, code) in [
            ("not json", "bad_json"),
            ("[1,2]", "bad_input"),
            (
                r#"{"schema_version":2,"module":"batch112","op":"parse_config_bool","input":{}}"#,
                "bad_schema_version",
            ),
            (
                r#"{"schema_version":1.0,"module":"batch112","op":"parse_config_bool","input":{}}"#,
                "bad_schema_version",
            ),
            (
                r#"{"schema_version":1,"module":"batch112","op":"save_mbot_config","input":{}}"#,
                "unsupported_op",
            ),
            (
                r#"{"schema_version":1,"module":"tgroute","op":"menu_key","input":{}}"#,
                "unsupported_op",
            ),
            (
                r#"{"schema_version":1,"module":"batch112","op":"parse_config_bool","input":[]}"#,
                "bad_input",
            ),
            (
                r#"{"schema_version":1,"module":"batch112","op":"parse_config_bool","input":{},"id":[1]}"#,
                "bad_id",
            ),
        ] {
            let r = call(line);
            assert_eq!(r.get("ok"), Some(&Json::Bool(false)), "{line}");
            assert_eq!(
                r.get("error").unwrap().get("code"),
                Some(&Json::Str(code.into())),
                "{line}"
            );
        }
    }

    #[test]
    fn json_int_fidelity_and_order() {
        let v = json::parse(r#"{"b":9007199254740993,"a":1}"#).unwrap();
        assert_eq!(v.get("b"), Some(&Json::Int(9007199254740993)));
        assert_eq!(json::to_string(&v), r#"{"b":9007199254740993,"a":1}"#);
        assert!(json::parse(&"[".repeat(200)).is_err());
        assert!(json::parse(r#""\ud800""#).is_err());
        assert_eq!(
            json::parse(r#""\ud83d\ude00""#).unwrap(),
            Json::Str("😀".into())
        );
    }
}
