//! i18n text lookup / fallback / placeholder formatting (pure logic).
//! Mirrors public Python `tgbot/i18n.py`: `normalize_lang`, `t`,
//! `menu_item_label`. No file loading, no sending: the string table is
//! generated into `i18n_table.rs` by `tools/gen_i18n_fixtures.py`.
//! Placeholder subset matches what STRINGS actually uses: `{name}` and
//! `{name:.Nf}` (plus `{{`/`}}` escapes). Anything else fails closed
//! and returns the raw text, like Python's except-path in `t`.

#[path = "i18n_table.rs"]
mod table;
pub use table::STRINGS;

pub const SUPPORTED_LANGS: [&str; 2] = ["zh", "en"];
pub const DEFAULT_LANG: &str = "zh";

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Arg<'a> {
    Text(&'a str),
    Int(i64),
    Float(f64),
}

/// Same as Python normalize_lang: zh variants -> "zh", en variants ->
/// "en", anything else (incl. None) -> None.
pub fn normalize_lang(value: Option<&str>) -> Option<&'static str> {
    let lowered = value?.trim().to_lowercase();
    match lowered.as_str() {
        "zh" | "zh-cn" | "zh-tw" | "zh-hans" | "chinese" | "中文" => Some("zh"),
        "en" | "en-us" | "en-gb" | "english" => Some("en"),
        _ => None,
    }
}

/// Lookup with fallback on a caller-supplied table
/// (key, zh, en): lang text, else default-lang text, else None.
/// Mirrors the entry.get(lang) -> entry.get(DEFAULT_LANG) chain in t().
pub fn lookup<'a>(
    table: &[(&str, Option<&'a str>, Option<&'a str>)],
    lang: Option<&str>,
    key: &str,
) -> Option<&'a str> {
    let lang = normalize_lang(lang).unwrap_or(DEFAULT_LANG);
    let (_, zh, en) = table.iter().find(|(k, _, _)| *k == key)?;
    let text = if lang == "en" { *en } else { *zh };
    text.or(*zh)
}

fn py_str(arg: Arg) -> String {
    match arg {
        Arg::Text(s) => s.to_string(),
        Arg::Int(i) => i.to_string(),
        Arg::Float(f) => {
            if f.is_nan() {
                "nan".into()
            } else if f.is_infinite() {
                if f > 0.0 { "inf".into() } else { "-inf".into() }
            } else {
                let s = format!("{f}");
                if s.contains('.') || s.contains('e') || s.contains('E') {
                    s
                } else {
                    format!("{s}.0")
                }
            }
        }
    }
}

/// Python str.format subset: {name}, {name:.Nf}, {{ and }} escapes.
/// On any error (missing arg, bad brace, unsupported spec, .Nf on
/// text) returns None; caller falls back to raw text like Python t().
pub fn format_text(text: &str, args: &[(&str, Arg)]) -> Option<String> {
    let mut out = String::with_capacity(text.len());
    let mut chars = text.chars().peekable();
    while let Some(c) = chars.next() {
        match c {
            '{' => {
                if chars.peek() == Some(&'{') {
                    chars.next();
                    out.push('{');
                    continue;
                }
                let mut field = String::new();
                loop {
                    match chars.next() {
                        Some('}') => break,
                        Some(ch) => field.push(ch),
                        None => return None,
                    }
                }
                let (name, spec) = match field.split_once(':') {
                    Some((n, s)) => (n, Some(s)),
                    None => (field.as_str(), None),
                };
                if name.is_empty()
                    || !name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
                    || name.chars().next().is_some_and(|c| c.is_ascii_digit())
                {
                    return None;
                }
                let arg = args.iter().find(|(k, _)| *k == name).map(|(_, v)| *v)?;
                match spec {
                    None => out.push_str(&py_str(arg)),
                    Some(s) => {
                        let prec: usize = s
                            .strip_prefix('.')
                            .and_then(|r| r.strip_suffix('f'))
                            .and_then(|n| n.parse().ok())?;
                        match arg {
                            Arg::Float(f) => out.push_str(&format!("{f:.prec$}")),
                            Arg::Int(i) => {
                                out.push_str(&format!("{:.prec$}", i as f64))
                            }
                            Arg::Text(_) => return None,
                        }
                    }
                }
            }
            '}' => {
                if chars.peek() == Some(&'}') {
                    chars.next();
                    out.push('}');
                } else {
                    return None;
                }
            }
            _ => out.push(c),
        }
    }
    Some(out)
}

/// Same as Python t(lang, key, **kwargs): missing key -> key itself;
/// missing lang text -> Chinese; format error -> raw text; no kwargs
/// -> raw text untouched.
pub fn t(lang: Option<&str>, key: &str, args: &[(&str, Arg)]) -> String {
    let Some(text) = lookup(STRINGS, lang, key) else {
        return key.to_string();
    };
    if args.is_empty() {
        return text.to_string();
    }
    format_text(text, args).unwrap_or_else(|| text.to_string())
}

/// Same as Python menu_item_label(key, lang="zh").
pub fn menu_item_label(key: &str, lang: Option<&str>) -> String {
    t(lang.or(Some(DEFAULT_LANG)), &format!("menu.{key}"), &[])
}
