//! M.Bot mail inbox pure-logic core (shadow pool; not wired to execution).
//! Python (`inbox.py` / `mailbox.py`, public v3.38) is the sole spec.
//! One JSON request on stdin -> one JSON response on stdout.
//! No network, no files, no env, no clock.

use serde_json::{json, Map, Value};
use std::io::Read;

const MAX_STDIN: usize = 1024 * 1024;
const BODY_PREVIEW_LEN: usize = 500;
const BODY_MAX_LEN: usize = 200_000;

// ---------- Python-semantics helpers ----------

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

/// Python `str(v)` for the scalar shapes these functions receive.
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".to_string(),
        Value::Bool(true) => "True".to_string(),
        Value::Bool(false) => "False".to_string(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{:.1}", f)
                } else {
                    format!("{}", f)
                }
            } else {
                n.to_string()
            }
        }
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

/// Python `str(v or "")`.
fn py_str_or_empty(v: &Value) -> String {
    if truthy(v) {
        py_str(v)
    } else {
        String::new()
    }
}

/// Python `int(v)`; None on TypeError/ValueError.
fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Some(i)
            } else if let Some(u) = n.as_u64() {
                i64::try_from(u).ok()
            } else {
                n.as_f64().map(|f| f as i64)
            }
        }
        Value::String(s) => {
            let t = s.trim();
            let (sign, digits) = match t.strip_prefix('-') {
                Some(rest) => (-1i64, rest),
                None => (1i64, t.strip_prefix('+').unwrap_or(t)),
            };
            if digits.is_empty()
                || digits.starts_with('_')
                || digits.ends_with('_')
                || digits.contains("__")
                || !digits.chars().all(|c| c.is_ascii_digit() || c == '_')
            {
                return None;
            }
            digits.replace('_', "").parse::<i64>().ok().map(|n| n * sign)
        }
        _ => None,
    }
}

fn split_on(s: &str, seps: impl Fn(char) -> bool) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    for c in s.chars() {
        if seps(c) {
            if !cur.is_empty() {
                out.push(std::mem::take(&mut cur));
            }
        } else {
            cur.push(c);
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

fn get<'a>(input: &'a Map<String, Value>, key: &str) -> &'a Value {
    input.get(key).unwrap_or(&Value::Null)
}

// ---------- inbox.py: domains ----------

fn clean_domains(value: &Value) -> Value {
    let items: Vec<Value> = match value {
        Value::String(s) => split_on(s, |c| c == ',' || c.is_whitespace())
            .into_iter()
            .map(Value::String)
            .collect(),
        Value::Array(a) => a.clone(),
        _ => return json!([]),
    };
    let mut out: Vec<String> = Vec::new();
    for item in &items {
        let item = match item {
            Value::Object(o) => {
                let d = o.get("domain").cloned().unwrap_or(Value::Null);
                if truthy(&d) {
                    d
                } else {
                    o.get("name").cloned().unwrap_or(Value::Null)
                }
            }
            other => other.clone(),
        };
        let text = py_str_or_empty(&item)
            .trim()
            .to_lowercase()
            .trim_matches('.')
            .to_string();
        if !text.is_empty() && !out.contains(&text) {
            out.push(text);
        }
    }
    json!(out)
}

fn parse_domains(value: &Value) -> Result<Value, String> {
    if value.is_null() {
        return Ok(Value::Null);
    }
    let sep = |c: char| c.is_whitespace() || matches!(c, ',' | ';' | '，' | '；');
    let parts: Vec<String> = match value {
        Value::String(s) => split_on(s, sep),
        Value::Array(a) => a
            .iter()
            .flat_map(|item| split_on(&py_str_or_empty(item), sep))
            .collect(),
        // Python iterates dict keys / raises TypeError on scalars;
        // the JSON contract only defines str/list/null here.
        _ => return Err("bad_input".to_string()),
    };
    let mut out: Vec<String> = Vec::new();
    for part in parts {
        let domain = part.trim().trim_matches('.').to_lowercase();
        if !domain.is_empty() && !out.contains(&domain) {
            out.push(domain);
        }
    }
    Ok(json!(out))
}

fn clean_domain_filter(domain: &Value) -> String {
    py_str_or_empty(domain)
        .trim()
        .to_lowercase()
        .trim_matches('.')
        .to_string()
}

fn matches_domain(address: &Value, domain: &str) -> bool {
    py_str_or_empty(address)
        .trim()
        .to_lowercase()
        .ends_with(&format!("@{}", domain))
}

// ---------- mailbox.py: params / pagination ----------

fn valid_domain(s: &str) -> bool {
    // ^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$
    if s.is_empty() || s.chars().count() > 253 {
        return false;
    }
    let labels: Vec<&str> = s.split('.').collect();
    if labels.len() < 2 {
        return false;
    }
    let (tld, rest) = labels.split_last().unwrap();
    if tld.len() < 2 || tld.len() > 63 || !tld.chars().all(|c| c.is_ascii_lowercase()) {
        return false;
    }
    rest.iter().all(|label| {
        !label.is_empty()
            && label.len() <= 63
            && label
                .chars()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
            && label.chars().next().unwrap().is_ascii_alphanumeric()
            && label.chars().last().unwrap().is_ascii_alphanumeric()
    })
}

fn clean_domain_param(domain: &Value) -> Result<Value, String> {
    let wanted = py_str_or_empty(domain)
        .trim()
        .to_lowercase()
        .trim_matches('.')
        .to_string();
    if wanted.is_empty() {
        return Ok(Value::Null);
    }
    if !valid_domain(&wanted) {
        return Err("域名格式不正确。".to_string());
    }
    Ok(json!(wanted))
}

fn clean_address_param(address: &Value) -> Result<Value, String> {
    let wanted = py_str_or_empty(address).trim().to_string();
    if wanted.is_empty() {
        return Ok(Value::Null);
    }
    // ^[^@\s]{1,64}@[^@\s]{1,253}$
    let mut parts = wanted.split('@');
    let ok = match (parts.next(), parts.next(), parts.next()) {
        (Some(local), Some(host), None) => {
            (1..=64).contains(&local.chars().count())
                && (1..=253).contains(&host.chars().count())
                && !wanted.chars().any(|c| c.is_whitespace())
        }
        _ => false,
    };
    if !ok {
        return Err("邮箱地址格式不正确。".to_string());
    }
    Ok(json!(wanted))
}

fn coerce_id(raw: &Value) -> Value {
    let text = py_str(raw).trim().to_string();
    if !text.is_empty() && text.chars().all(|c| c.is_ascii_digit()) {
        if let Ok(n) = text.parse::<i64>() {
            return json!(n);
        }
    }
    json!(text)
}

fn clamp_limit(limit: &Value, default: &Value) -> Value {
    match py_int(limit) {
        Some(n) => json!(n.clamp(1, 200)),
        None => {
            if default.is_null() {
                json!(20)
            } else {
                default.clone()
            }
        }
    }
}

fn clamp_offset(offset: &Value) -> Value {
    match py_int(offset) {
        Some(n) => json!(n.max(0)),
        None => json!(0),
    }
}

fn sanitize_address_row(row: &Value) -> Value {
    let empty = Map::new();
    let row = row.as_object().unwrap_or(&empty);
    let name_v = row.get("name").cloned().unwrap_or(Value::Null);
    let name_v = if truthy(&name_v) {
        name_v
    } else {
        row.get("address").cloned().unwrap_or(Value::Null)
    };
    let name = py_str_or_empty(&name_v);
    let created = row.get("created_at").cloned().unwrap_or(Value::Null);
    json!({
        "id": row.get("id").cloned().unwrap_or(Value::Null),
        "name": name,
        "address": name,
        "mail_count": row.get("mail_count").cloned().unwrap_or(Value::Null),
        "created_at": if truthy(&created) { created } else { json!("") },
    })
}

fn page_total(data: &Value) -> Value {
    if let Value::Object(o) = data {
        if let Some(n) = py_int(o.get("count").unwrap_or(&Value::Null)) {
            return json!(n.max(0));
        }
    }
    Value::Null
}

fn page_payload(page: &Value, limit: &Value, offset: &Value) -> Value {
    let empty = Map::new();
    let page = page.as_object().unwrap_or(&empty);
    let results = page.get("results").cloned().unwrap_or(Value::Null);
    json!({
        "ok": true,
        "configured": true,
        "results": if truthy(&results) { results } else { json!([]) },
        "total": page.get("total").cloned().unwrap_or(Value::Null),
        "has_more": truthy(page.get("has_more").unwrap_or(&Value::Null)),
        "limit": page.get("limit").cloned().unwrap_or_else(|| limit.clone()),
        "offset": page.get("offset").cloned().unwrap_or_else(|| offset.clone()),
    })
}

// ---------- inbox.py: extract_code ----------

fn code_from_metadata(metadata: &Value) -> Option<String> {
    match metadata {
        Value::Null => None,
        Value::String(s) => {
            let t = s.trim();
            if t.is_empty() {
                return None;
            }
            let parsed: Value = serde_json::from_str(t).ok()?;
            code_from_metadata(&parsed)
        }
        Value::Array(a) => a.iter().find_map(code_from_metadata),
        Value::Object(o) => {
            if let Some(ai) = o.get("ai_extract") {
                return code_from_metadata(ai);
            }
            if let Some(kind) = o.get("type") {
                if kind.as_str() != Some("auth_code") {
                    return None;
                }
            }
            let result = o.get("result").cloned().unwrap_or(Value::Null);
            let result = match &result {
                Value::Array(a) => a.first().cloned().unwrap_or(Value::Null),
                other => other.clone(),
            };
            if result.is_null() {
                return None;
            }
            let text = py_str(&result).trim().to_string();
            if !text.is_empty()
                && text.chars().count() <= 32
                && text.chars().any(|c| c.is_numeric())
            {
                Some(text)
            } else {
                None
            }
        }
        _ => None,
    }
}

const ZH_KEYWORDS: &[&str] = &[
    "验证码", "校验码", "验证代码", "动态码", "一次性密码", "一次性代码", "安全码",
    "认证码", "授权码",
];
// Alternation order mirrors _KEYWORD_RE; \s+ written as single space marker.
const EN_KEYWORDS: &[&str] = &[
    "verification code",
    "verify code",
    "security code",
    "authentication code",
    "auth code",
    "one-time code",
    "one time code",
    "passcode",
    "pin code",
    "otp",
    "code",
];

fn is_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// Keyword matches (start, end) in char indices, regex scan order.
fn keyword_matches(chars: &[char]) -> Vec<(usize, usize)> {
    let lower: Vec<char> = chars.iter().flat_map(|c| c.to_lowercase()).collect();
    // Lowercasing can change length for exotic chars; only trust the
    // aligned case (all keyword-relevant text is length-stable).
    let aligned = lower.len() == chars.len();
    let hay: &[char] = if aligned { &lower } else { chars };
    let mut out = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let mut matched: Option<usize> = None;
        for kw in ZH_KEYWORDS {
            let k: Vec<char> = kw.chars().collect();
            if chars[i..].starts_with(&k) {
                matched = Some(i + k.len());
                break;
            }
        }
        if matched.is_none() && aligned {
            for kw in EN_KEYWORDS {
                // pattern with flexible whitespace / one[- ]time
                let pat: Vec<char> = kw.chars().collect();
                let mut j = i;
                let mut p = 0;
                let mut ok = true;
                while p < pat.len() {
                    if pat[p] == ' ' {
                        if j >= hay.len() || !hay[j].is_whitespace() {
                            ok = false;
                            break;
                        }
                        while j < hay.len() && hay[j].is_whitespace() {
                            j += 1;
                        }
                        p += 1;
                    } else if j < hay.len() && hay[j] == pat[p] {
                        j += 1;
                        p += 1;
                    } else {
                        ok = false;
                        break;
                    }
                }
                if ok {
                    let before_ok = i == 0 || !is_word(chars[i - 1]);
                    let after_ok = j >= chars.len() || !is_word(chars[j]);
                    if before_ok && after_ok {
                        matched = Some(j);
                        break;
                    }
                }
            }
        }
        match matched {
            Some(end) => {
                out.push((i, end));
                i = end;
            }
            None => i += 1,
        }
    }
    out
}

/// _TOKEN_RE matches inside a window: (start, end, text), char indices.
fn token_matches(chars: &[char]) -> Vec<(usize, usize, String)> {
    let mut out = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        if i > 0 && chars[i - 1].is_ascii_alphanumeric() {
            i += 1;
            continue;
        }
        // \d{3}[- ]\d{3,4}
        let mut hit: Option<usize> = None;
        if i + 7 <= chars.len()
            && chars[i..i + 3].iter().all(|c| c.is_numeric())
            && (chars[i + 3] == '-' || chars[i + 3] == ' ')
        {
            for take in [4usize, 3] {
                let end = i + 4 + take;
                if end <= chars.len()
                    && chars[i + 4..end].iter().all(|c| c.is_numeric())
                    && (end == chars.len() || !chars[end].is_ascii_alphanumeric())
                {
                    hit = Some(end);
                    break;
                }
            }
        }
        if hit.is_none() && chars[i].is_ascii_alphanumeric() {
            let mut end = i;
            while end < chars.len() && chars[end].is_ascii_alphanumeric() {
                end += 1;
            }
            if (4..=8).contains(&(end - i)) {
                hit = Some(end);
            } else {
                i = end;
                continue;
            }
        }
        match hit {
            Some(end) => {
                out.push((i, end, chars[i..end].iter().collect()));
                i = end;
            }
            None => i += 1,
        }
    }
    out
}

fn valid_token(token: &str) -> (bool, String) {
    let compact: String = token.chars().filter(|c| *c != '-' && *c != ' ').collect();
    (compact.chars().any(|c| c.is_numeric()), compact)
}

fn is_date_part(chars: &[char], start: usize, end: usize) -> bool {
    let before: String = chars[start.saturating_sub(3)..start].iter().collect();
    let after: String = chars[end..(end + 3).min(chars.len())].iter().collect();
    let b: Vec<char> = before.chars().collect();
    if b.len() >= 2 && b[b.len() - 2].is_numeric() && matches!(b[b.len() - 1], '-' | '/' | '.') {
        return true;
    }
    let a: Vec<char> = after.chars().collect();
    if a.len() >= 2 && matches!(a[0], '-' | '/' | '.') && a[1].is_numeric() {
        return true;
    }
    after.starts_with('年') || after.starts_with('月')
}

fn is_year(compact: &str) -> bool {
    let c: Vec<char> = compact.chars().collect();
    c.len() == 4
        && (compact.starts_with("19") || compact.starts_with("20"))
        && c.iter().all(|x| x.is_numeric())
}

fn gap_is_filler(gap: &[char]) -> bool {
    // [\s:：是为]*  |  [\s:：]*is[\s:：]*
    if gap
        .iter()
        .all(|c| c.is_whitespace() || matches!(c, ':' | '：' | '是' | '为'))
    {
        return true;
    }
    let s: String = gap.iter().collect::<String>().to_lowercase();
    let t = s.trim_matches(|c: char| c.is_whitespace() || c == ':' || c == '：');
    t == "is"
}

fn extract_code(text: &Value, metadata: &Value) -> Value {
    if let Some(found) = code_from_metadata(metadata) {
        return json!(found);
    }
    let text = py_str_or_empty(text);
    if text.is_empty() {
        return Value::Null;
    }
    let chars: Vec<char> = text.chars().collect();
    for (mstart, mend) in keyword_matches(&chars) {
        let window_end = (mend + 60).min(chars.len());
        for (ts, te, tok) in token_matches(&chars[mend..window_end]) {
            let (ok, compact) = valid_token(&tok);
            if !ok {
                continue;
            }
            let (start, end) = (mend + ts, mend + te);
            if is_date_part(&chars, start, end) {
                continue;
            }
            if is_year(&compact) && !gap_is_filler(&chars[mend..start]) {
                continue;
            }
            return json!(compact);
        }
        let before_start = mstart.saturating_sub(30);
        for (ts, te, tok) in token_matches(&chars[before_start..mstart])
            .into_iter()
            .rev()
        {
            let (ok, compact) = valid_token(&tok);
            if !ok {
                continue;
            }
            let (start, end) = (before_start + ts, before_start + te);
            if chars[end..mstart]
                .iter()
                .any(|c| matches!(c, '。' | '；' | ';' | '.' | '!' | '！' | '?' | '？' | '\n'))
            {
                continue;
            }
            if is_date_part(&chars, start, end) || is_year(&compact) {
                continue;
            }
            return json!(compact);
        }
    }
    // Standalone 6-digit fallback.
    let mut i = 0;
    while i + 6 <= chars.len() {
        let seg = &chars[i..i + 6];
        if seg.iter().all(|c| c.is_ascii_digit())
            && (i == 0 || !chars[i - 1].is_ascii_alphanumeric())
            && (i + 6 == chars.len() || !chars[i + 6].is_ascii_alphanumeric())
            && !is_date_part(&chars, i, i + 6)
        {
            return json!(seg.iter().collect::<String>());
        }
        i += 1;
    }
    Value::Null
}

// ---------- HTML: unescape / escape / strip / sanitize ----------

fn unescape_html(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] == '&' {
            if let Some(semi) = (i + 1..(i + 12).min(chars.len())).find(|&j| chars[j] == ';') {
                let ent: String = chars[i + 1..semi].iter().collect();
                let decoded: Option<String> = if let Some(num) = ent.strip_prefix('#') {
                    let cp = if let Some(hex) =
                        num.strip_prefix('x').or_else(|| num.strip_prefix('X'))
                    {
                        u32::from_str_radix(hex, 16).ok()
                    } else {
                        num.parse::<u32>().ok()
                    };
                    cp.and_then(char::from_u32).map(|c| c.to_string())
                } else {
                    match ent.as_str() {
                        "amp" => Some("&".into()),
                        "lt" => Some("<".into()),
                        "gt" => Some(">".into()),
                        "quot" => Some("\"".into()),
                        "apos" => Some("'".into()),
                        "nbsp" => Some("\u{a0}".into()),
                        "copy" => Some("©".into()),
                        "reg" => Some("®".into()),
                        "hellip" => Some("…".into()),
                        "mdash" => Some("—".into()),
                        "ndash" => Some("–".into()),
                        "laquo" => Some("«".into()),
                        "raquo" => Some("»".into()),
                        "middot" => Some("·".into()),
                        "bull" => Some("•".into()),
                        "trade" => Some("™".into()),
                        _ => None,
                    }
                };
                if let Some(d) = decoded {
                    out.push_str(&d);
                    i = semi + 1;
                    continue;
                }
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

fn escape_html(s: &str) -> String {
    // html.escape(s) with quote=True
    let mut out = String::new();
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#x27;"),
            _ => out.push(c),
        }
    }
    out
}

fn strip_html(text: &str) -> String {
    let lower = text.to_lowercase();
    let mut stage = String::new();
    let mut rest = text;
    let mut rest_lower = lower.as_str();
    // Remove <script|style ...>...</script|style> blocks first.
    loop {
        let mut best: Option<(usize, &str)> = None;
        for tag in ["script", "style"] {
            if let Some(pos) = rest_lower.find(&format!("<{}", tag)) {
                let after = pos + 1 + tag.len();
                let boundary = rest_lower[after..]
                    .chars()
                    .next()
                    .map(|c| !(c.is_ascii_alphanumeric()))
                    .unwrap_or(false);
                if boundary && best.map(|(b, _)| pos < b).unwrap_or(true) {
                    best = Some((pos, tag));
                }
            }
        }
        let Some((pos, tag)) = best else { break };
        let Some(open_end) = rest[pos..].find('>') else { break };
        let content_start = pos + open_end + 1;
        let close = format!("</{}>", tag);
        let Some(close_pos) = rest_lower[content_start..].find(&close) else {
            break;
        };
        stage.push_str(&rest[..pos]);
        stage.push(' ');
        let next = content_start + close_pos + close.len();
        rest = &rest[next..];
        rest_lower = &rest_lower[next..];
    }
    stage.push_str(rest);
    // Then every remaining <[^>]+> -> space.
    let mut out = String::new();
    let chars: Vec<char> = stage.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] == '<' {
            if let Some(end) = (i + 1..chars.len()).find(|&j| chars[j] == '>') {
                if end > i + 1 {
                    out.push(' ');
                    i = end + 1;
                    continue;
                }
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    unescape_html(&out)
}

const ALLOWED_TAGS: &[&str] = &[
    "p", "br", "div", "span", "b", "i", "strong", "em", "ul", "ol", "li", "table", "tr",
    "td", "th", "h1", "h2", "h3", "h4", "pre", "blockquote",
];

fn sanitize_mail_html(raw: &str) -> String {
    let chars: Vec<char> = raw.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    let mut text_buf = String::new();
    let flush = |buf: &mut String, out: &mut String| {
        if !buf.is_empty() {
            out.push_str(&escape_html(&unescape_html(buf)));
            buf.clear();
        }
    };
    while i < chars.len() {
        if chars[i] != '<' {
            text_buf.push(chars[i]);
            i += 1;
            continue;
        }
        // comment
        if chars[i..].starts_with(&['<', '!', '-', '-']) {
            flush(&mut text_buf, &mut out);
            match (i + 4..chars.len().saturating_sub(2))
                .find(|&j| chars[j..].starts_with(&['-', '-', '>']))
            {
                Some(end) => i = end + 3,
                None => i = chars.len(),
            }
            continue;
        }
        // declaration / processing instruction: drop to '>'
        if i + 1 < chars.len() && (chars[i + 1] == '!' || chars[i + 1] == '?') {
            flush(&mut text_buf, &mut out);
            match (i..chars.len()).find(|&j| chars[j] == '>') {
                Some(end) => i = end + 1,
                None => i = chars.len(),
            }
            continue;
        }
        let is_end = i + 1 < chars.len() && chars[i + 1] == '/';
        let name_start = if is_end { i + 2 } else { i + 1 };
        if name_start >= chars.len() || !chars[name_start].is_ascii_alphabetic() {
            // Not a tag: HTMLParser reports '<' as data.
            text_buf.push('<');
            i += 1;
            continue;
        }
        let mut name_end = name_start;
        while name_end < chars.len()
            && !chars[name_end].is_whitespace()
            && chars[name_end] != '/'
            && chars[name_end] != '>'
        {
            name_end += 1;
        }
        let tag: String = chars[name_start..name_end]
            .iter()
            .collect::<String>()
            .to_lowercase();
        // Scan to '>' respecting quoted attribute values.
        let mut j = name_end;
        let mut quote: Option<char> = None;
        let mut gt: Option<usize> = None;
        while j < chars.len() {
            match quote {
                Some(q) => {
                    if chars[j] == q {
                        quote = None;
                    }
                }
                None => match chars[j] {
                    '"' | '\'' => quote = Some(chars[j]),
                    '>' => {
                        gt = Some(j);
                        break;
                    }
                    _ => {}
                },
            }
            j += 1;
        }
        let Some(gt) = gt else {
            // Incomplete tag at EOF: HTMLParser drops it.
            break;
        };
        flush(&mut text_buf, &mut out);
        let self_closing = gt > name_end && chars[gt - 1] == '/';
        if is_end {
            if ALLOWED_TAGS.contains(&tag.as_str()) && tag != "br" {
                out.push_str(&format!("</{}>", tag));
            }
            i = gt + 1;
            continue;
        }
        if ALLOWED_TAGS.contains(&tag.as_str()) {
            out.push_str(&format!("<{}>", tag));
            if self_closing && tag != "br" {
                out.push_str(&format!("</{}>", tag));
            }
        }
        i = gt + 1;
        if (tag == "script" || tag == "style") && !self_closing {
            // CDATA content until the matching end tag; escaped as data.
            let close: Vec<char> = format!("</{}", tag).chars().collect();
            let lower_rest: String = chars[i..].iter().collect::<String>().to_lowercase();
            let close_str: String = close.iter().collect();
            match lower_rest.find(&close_str) {
                Some(pos) => {
                    let content: String = chars[i..i + pos].iter().collect();
                    out.push_str(&escape_html(&content));
                    i += pos; // end tag handled by main loop
                }
                None => {
                    let content: String = chars[i..].iter().collect();
                    out.push_str(&escape_html(&content));
                    i = chars.len();
                }
            }
        }
    }
    flush(&mut text_buf, &mut out);
    out
}

// ---------- header / transfer decoding ----------

fn b64_decode(s: &str) -> Option<Vec<u8>> {
    let mut vals = Vec::new();
    for c in s.chars() {
        let v = match c {
            'A'..='Z' => c as u32 - 'A' as u32,
            'a'..='z' => c as u32 - 'a' as u32 + 26,
            '0'..='9' => c as u32 - '0' as u32 + 52,
            '+' => 62,
            '/' => 63,
            '=' => break,
            c if c.is_whitespace() => continue,
            _ => return None,
        };
        vals.push(v);
    }
    let mut out = Vec::new();
    for chunk in vals.chunks(4) {
        if chunk.len() < 2 {
            break;
        }
        let n = (chunk[0] << 18)
            | (chunk[1] << 12)
            | (chunk.get(2).copied().unwrap_or(0) << 6)
            | chunk.get(3).copied().unwrap_or(0);
        out.push((n >> 16) as u8);
        if chunk.len() > 2 {
            out.push((n >> 8) as u8);
        }
        if chunk.len() > 3 {
            out.push(n as u8);
        }
    }
    Some(out)
}

fn qp_decode(s: &str, header: bool) -> Vec<u8> {
    let bytes = s.as_bytes();
    let mut out = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        match bytes[i] {
            b'=' if i + 2 < bytes.len() => {
                let hex = std::str::from_utf8(&bytes[i + 1..i + 3]).unwrap_or("");
                if let Ok(v) = u8::from_str_radix(hex, 16) {
                    out.push(v);
                    i += 3;
                } else if bytes[i + 1] == b'\r' || bytes[i + 1] == b'\n' {
                    i += 2; // soft line break
                    while i < bytes.len() && (bytes[i] == b'\r' || bytes[i] == b'\n') {
                        i += 1;
                    }
                } else {
                    out.push(bytes[i]);
                    i += 1;
                }
            }
            b'_' if header => {
                out.push(b' ');
                i += 1;
            }
            b => {
                out.push(b);
                i += 1;
            }
        }
    }
    out
}

fn decode_bytes(bytes: &[u8], charset: &str) -> String {
    // utf-8/ascii/unknown -> utf-8 replace (Python fallback); latin-1 exact.
    match charset.to_lowercase().as_str() {
        "iso-8859-1" | "latin1" | "latin-1" => bytes.iter().map(|b| *b as char).collect(),
        _ => String::from_utf8_lossy(bytes).into_owned(),
    }
}

fn decode_header(value: &Value) -> String {
    if !truthy(value) {
        return String::new();
    }
    let s = py_str(value);
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    let mut last_was_word = false;
    while i < chars.len() {
        if chars[i..].starts_with(&['=', '?']) {
            // =?charset?B|Q?text?=
            let rest: String = chars[i..].iter().collect();
            let parts: Vec<&str> = rest.splitn(5, '?').collect();
            if parts.len() == 5 && parts[4].starts_with('=') {
                let (charset, enc, text) = (parts[1], parts[2], parts[3]);
                let bytes = if enc.eq_ignore_ascii_case("b") {
                    b64_decode(text)
                } else if enc.eq_ignore_ascii_case("q") {
                    Some(qp_decode(text, true))
                } else {
                    None
                };
                if let Some(bytes) = bytes {
                    out.push_str(&decode_bytes(&bytes, charset));
                    i += 2 + charset.chars().count() + 1 + enc.chars().count() + 1
                        + text.chars().count() + 2;
                    last_was_word = true;
                    continue;
                }
            }
        }
        if last_was_word && chars[i].is_whitespace() {
            // Whitespace between adjacent encoded-words is dropped.
            let mut j = i;
            while j < chars.len() && chars[j].is_whitespace() {
                j += 1;
            }
            if chars[j..].starts_with(&['=', '?']) {
                i = j;
                continue;
            }
        }
        out.push(chars[i]);
        if !chars[i].is_whitespace() {
            last_was_word = false;
        }
        i += 1;
    }
    out.trim().to_string()
}

// ---------- normalize_mail ----------

fn parse_headers(head: &str) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = Vec::new();
    for line in head.lines() {
        if (line.starts_with(' ') || line.starts_with('\t')) && !out.is_empty() {
            let last = out.last_mut().unwrap();
            last.1.push(' ');
            last.1.push_str(line.trim());
        } else if let Some((k, v)) = line.split_once(':') {
            out.push((k.trim().to_lowercase(), v.trim().to_string()));
        }
    }
    out
}

fn header_get<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers
        .iter()
        .find(|(k, _)| k == name)
        .map(|(_, v)| v.as_str())
}

fn split_head_body(raw: &str) -> (String, String) {
    if let Some(pos) = raw.find("\r\n\r\n") {
        (raw[..pos].to_string(), raw[pos + 4..].to_string())
    } else if let Some(pos) = raw.find("\n\n") {
        (raw[..pos].to_string(), raw[pos + 2..].to_string())
    } else if raw.contains(':') && !raw.contains('\n') {
        (raw.to_string(), String::new())
    } else {
        (String::new(), raw.to_string())
    }
}

fn part_body_text(headers: &[(String, String)], body: &str) -> String {
    let enc = header_get(headers, "content-transfer-encoding")
        .unwrap_or("")
        .to_lowercase();
    let ctype = header_get(headers, "content-type").unwrap_or("");
    let charset = ctype
        .split(';')
        .skip(1)
        .find_map(|p| {
            let (k, v) = p.trim().split_once('=')?;
            if k.trim().eq_ignore_ascii_case("charset") {
                Some(v.trim().trim_matches('"').to_string())
            } else {
                None
            }
        })
        .unwrap_or_else(|| "utf-8".to_string());
    let bytes = match enc.trim() {
        "base64" => b64_decode(body).unwrap_or_else(|| body.as_bytes().to_vec()),
        "quoted-printable" => qp_decode(body, false),
        _ => body.as_bytes().to_vec(),
    };
    decode_bytes(&bytes, &charset)
}

fn content_type_of(headers: &[(String, String)]) -> String {
    header_get(headers, "content-type")
        .unwrap_or("text/plain")
        .split(';')
        .next()
        .unwrap_or("text/plain")
        .trim()
        .to_lowercase()
}

/// (subject, plain, html) mirroring _parse_raw_full for the shapes the
/// Worker returns; full MIME trees beyond one multipart level are a
/// documented ambiguity (see SPEC.md).
fn parse_raw_full(raw: &Value) -> (String, String, String) {
    let raw = match raw {
        Value::String(s) => s.clone(),
        Value::Null => return (String::new(), String::new(), String::new()),
        other => py_str(other),
    };
    if raw.trim().is_empty() {
        return (String::new(), String::new(), String::new());
    }
    let (head, body) = split_head_body(&raw);
    let headers = parse_headers(&head);
    let subject = decode_header(&json!(header_get(&headers, "subject").unwrap_or("")));
    let mut plain: Vec<String> = Vec::new();
    let mut html_parts: Vec<String> = Vec::new();
    let ctype = content_type_of(&headers);
    if ctype.starts_with("multipart/") {
        let boundary = header_get(&headers, "content-type")
            .and_then(|ct| {
                ct.split(';').skip(1).find_map(|p| {
                    let (k, v) = p.trim().split_once('=')?;
                    if k.trim().eq_ignore_ascii_case("boundary") {
                        Some(v.trim().trim_matches('"').to_string())
                    } else {
                        None
                    }
                })
            })
            .unwrap_or_default();
        if !boundary.is_empty() {
            for chunk in body.split(&format!("--{}", boundary)).skip(1) {
                let chunk = chunk.strip_prefix("--").unwrap_or(chunk);
                let chunk = chunk.trim_start_matches(['\r', '\n']);
                if chunk.trim().is_empty() {
                    continue;
                }
                let (phead, pbody) = split_head_body(chunk);
                let ph = parse_headers(&phead);
                let disp = header_get(&ph, "content-disposition").unwrap_or("");
                if disp.to_lowercase().starts_with("attachment") {
                    continue;
                }
                let pct = content_type_of(&ph);
                let pbody = pbody.trim_end_matches(['\r', '\n']);
                if pct == "text/plain" {
                    plain.push(part_body_text(&ph, pbody));
                } else if pct == "text/html" {
                    html_parts.push(part_body_text(&ph, pbody));
                }
            }
        }
    } else if ctype == "text/plain" {
        plain.push(part_body_text(&headers, &body));
    } else if ctype == "text/html" {
        html_parts.push(part_body_text(&headers, &body));
    }
    (
        subject,
        plain
            .into_iter()
            .filter(|p| !p.trim().is_empty())
            .collect::<Vec<_>>()
            .join("\n"),
        html_parts.join("\n"),
    )
}

fn truncate_chars(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn normalize_mail(row: &Value, full: bool) -> Value {
    let empty = Map::new();
    let row = row.as_object().unwrap_or(&empty);
    let raw = row.get("raw").cloned().unwrap_or(Value::Null);
    let (mut subject, plain, html_body) = parse_raw_full(&raw);
    let mut body = if !plain.trim().is_empty() {
        plain.clone()
    } else {
        strip_html(&html_body)
    };
    if subject.is_empty() {
        subject = decode_header(row.get("subject").unwrap_or(&Value::Null));
    }
    if body.trim().is_empty() {
        let b = row.get("body").cloned().unwrap_or(Value::Null);
        let b = if truthy(&b) {
            b
        } else {
            row.get("text").cloned().unwrap_or(Value::Null)
        };
        body = py_str_or_empty(&b);
        if body.contains('<') && body.contains('>') {
            body = strip_html(&body);
        }
    }
    let preview = truncate_chars(
        &split_on(&body, |c| c.is_whitespace()).join(" "),
        BODY_PREVIEW_LEN,
    );
    let id_v = row.get("id").cloned().unwrap_or(Value::Null);
    let mail_id = match py_int(&id_v) {
        Some(n) => json!(n),
        None => id_v,
    };
    let or_empty = |k: &str| {
        let v = row.get(k).cloned().unwrap_or(Value::Null);
        if truthy(&v) {
            v
        } else {
            json!("")
        }
    };
    let mut result = json!({
        "id": mail_id,
        "address": or_empty("address"),
        "source": or_empty("source"),
        "subject": subject,
        "code": extract_code(
            &json!(format!("{}\n{}", subject, body)),
            row.get("metadata").unwrap_or(&Value::Null),
        ),
        "created_at": or_empty("created_at"),
        "body_preview": preview,
    });
    if full {
        let full_text = if !plain.trim().is_empty() {
            plain.clone()
        } else {
            body.clone()
        };
        let obj = result.as_object_mut().unwrap();
        obj.insert(
            "body_full".into(),
            json!(truncate_chars(&full_text, BODY_MAX_LEN)),
        );
        obj.insert(
            "body_truncated".into(),
            json!(full_text.chars().count() > BODY_MAX_LEN),
        );
        obj.insert(
            "html_sanitized".into(),
            json!(if !plain.trim().is_empty() {
                String::new()
            } else {
                truncate_chars(&sanitize_mail_html(&html_body), BODY_MAX_LEN)
            }),
        );
    }
    result
}

// ---------- envelope dispatch ----------

fn dispatch(op: &str, input: &Map<String, Value>) -> Result<Value, (String, String)> {
    let bad = |msg: &str| ("bad_input".to_string(), msg.to_string());
    Ok(match op {
        "clean_domains" => clean_domains(get(input, "value")),
        "parse_domains" => parse_domains(get(input, "value")).map_err(|_| {
            bad("parse_domains value must be string, list or null")
        })?,
        "extract_code" => extract_code(get(input, "text"), get(input, "metadata")),
        "strip_html" => json!(strip_html(&py_str_or_empty(get(input, "text")))),
        "sanitize_mail_html" => {
            json!(sanitize_mail_html(&py_str_or_empty(get(input, "html"))))
        }
        "decode_header" => json!(decode_header(get(input, "value"))),
        "clamp_limit" => clamp_limit(get(input, "limit"), get(input, "default")),
        "clamp_offset" => clamp_offset(get(input, "offset")),
        "clean_domain_filter" => json!(clean_domain_filter(get(input, "domain"))),
        "matches_domain" => json!(matches_domain(
            get(input, "address"),
            &py_str_or_empty(get(input, "domain"))
        )),
        "sanitize_address_row" => sanitize_address_row(get(input, "row")),
        "page_total" => page_total(get(input, "data")),
        "coerce_id" => coerce_id(get(input, "raw")),
        "clean_domain_param" => {
            clean_domain_param(get(input, "domain")).map_err(|m| bad(&m))?
        }
        "clean_address_param" => {
            clean_address_param(get(input, "address")).map_err(|m| bad(&m))?
        }
        "page_payload" => {
            page_payload(get(input, "page"), get(input, "limit"), get(input, "offset"))
        }
        "normalize_mail" => normalize_mail(
            get(input, "row"),
            truthy(get(input, "full")),
        ),
        _ => {
            return Err((
                "unknown_op".to_string(),
                format!("unknown op: {}", op),
            ))
        }
    })
}

fn run() -> (Value, i32) {
    let mut buf = Vec::new();
    let read = std::io::stdin()
        .take((MAX_STDIN + 1) as u64)
        .read_to_end(&mut buf);
    if read.is_err() {
        return (err_env("internal", "stdin read failed"), 1);
    }
    if buf.len() > MAX_STDIN {
        return (err_env("bad_input", "stdin exceeds 1MiB"), 1);
    }
    let req: Value = match serde_json::from_slice(&buf) {
        Ok(v) => v,
        Err(e) => return (err_env("bad_json", &e.to_string()), 1),
    };
    if req.get("schema_version").and_then(Value::as_i64) != Some(1) {
        return (
            err_env("bad_schema_version", "schema_version must be 1"),
            1,
        );
    }
    let op = req.get("op").and_then(Value::as_str).unwrap_or("");
    let empty = Map::new();
    let input = req
        .get("input")
        .and_then(Value::as_object)
        .unwrap_or(&empty);
    match dispatch(op, input) {
        Ok(result) => (json!({"schema_version": 1, "ok": true, "result": result}), 0),
        Err((code, message)) => (err_env(&code, &message), 1),
    }
}

fn err_env(code: &str, message: &str) -> Value {
    json!({"schema_version": 1, "ok": false,
           "error": {"code": code, "message": message}})
}

fn main() {
    let (out, code) = run();
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn domains_dedupe_lowercase() {
        assert_eq!(
            clean_domains(&json!("Example.COM, example.com .Foo.Bar.")),
            json!(["example.com", "foo.bar"])
        );
    }

    #[test]
    fn code_keyword_and_standalone() {
        assert_eq!(
            extract_code(&json!("您的验证码是 483920，10 分钟内有效"), &Value::Null),
            json!("483920")
        );
        assert_eq!(
            extract_code(&json!("Copyright 2026"), &Value::Null),
            Value::Null
        );
    }

    #[test]
    fn sanitize_drops_script_and_attrs() {
        assert_eq!(
            sanitize_mail_html("<p onclick=\"x()\">hi<script>alert(1)</script></p>"),
            "<p>hialert(1)</p>"
        );
    }

    #[test]
    fn clamp_and_params() {
        assert_eq!(clamp_limit(&json!(999), &Value::Null), json!(200));
        assert_eq!(clamp_offset(&json!(-3)), json!(0));
        assert!(clean_domain_param(&json!("bad_domain")).is_err());
    }
}
