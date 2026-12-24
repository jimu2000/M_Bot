//! Version-check and log-aggregate pure logic.
//! Mirrors python/vlog_reference.py (assumed interface pending the
//! v3.9 version/log reference file; see that module's header).
//! No network, no execution, no system calls.

use crate::json::{obj, Json};
use std::cmp::Ordering;
use std::collections::BTreeMap;

// ---------- version ----------

#[derive(Clone, Debug, PartialEq)]
enum PreId {
    Num(i64),
    Text(String),
}

struct Parsed {
    core: Vec<i64>,
    pre: Vec<PreId>,
    normalized: String,
}

fn parse_version(text: &str) -> Option<Parsed> {
    let mut s = text.trim();
    if let Some(rest) = s.strip_prefix(['v', 'V']) {
        s = rest;
    }
    if s.is_empty() {
        return None;
    }
    let s = s.split('+').next().unwrap_or("");
    let (core_text, pre_text) = match s.split_once('-') {
        Some((c, p)) => (c, Some(p)),
        None => (s, None),
    };
    if core_text.is_empty() {
        return None;
    }
    let mut core = Vec::new();
    for part in core_text.split('.') {
        if part.is_empty() || !part.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        core.push(part.parse::<i64>().ok()?);
    }
    let mut pre = Vec::new();
    if let Some(pre_text) = pre_text {
        if pre_text.is_empty() {
            return None;
        }
        for ident in pre_text.split('.') {
            if ident.is_empty()
                || !ident
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-')
            {
                return None;
            }
            if ident.bytes().all(|b| b.is_ascii_digit()) {
                pre.push(PreId::Num(ident.parse::<i64>().ok()?));
            } else {
                pre.push(PreId::Text(ident.to_string()));
            }
        }
    }
    let mut normalized = core
        .iter()
        .map(|n| n.to_string())
        .collect::<Vec<_>>()
        .join(".");
    if !pre.is_empty() {
        let ids: Vec<String> = pre
            .iter()
            .map(|id| match id {
                PreId::Num(n) => n.to_string(),
                PreId::Text(t) => t.clone(),
            })
            .collect();
        normalized.push('-');
        normalized.push_str(&ids.join("."));
    }
    Some(Parsed {
        core,
        pre,
        normalized,
    })
}

fn cmp_i64(a: i64, b: i64) -> i64 {
    match a.cmp(&b) {
        Ordering::Less => -1,
        Ordering::Equal => 0,
        Ordering::Greater => 1,
    }
}

fn compare_parsed(a: &Parsed, b: &Parsed) -> i64 {
    let width = a.core.len().max(b.core.len());
    for i in 0..width {
        let x = a.core.get(i).copied().unwrap_or(0);
        let y = b.core.get(i).copied().unwrap_or(0);
        if x != y {
            return cmp_i64(x, y);
        }
    }
    if a.pre.is_empty() && b.pre.is_empty() {
        return 0;
    }
    if a.pre.is_empty() {
        return 1; // release > prerelease
    }
    if b.pre.is_empty() {
        return -1;
    }
    for (x, y) in a.pre.iter().zip(b.pre.iter()) {
        if x == y {
            continue;
        }
        return match (x, y) {
            (PreId::Num(m), PreId::Num(n)) => cmp_i64(*m, *n),
            (PreId::Num(_), PreId::Text(_)) => -1,
            (PreId::Text(_), PreId::Num(_)) => 1,
            (PreId::Text(s), PreId::Text(t)) => match s.cmp(t) {
                Ordering::Less => -1,
                Ordering::Equal => 0,
                Ordering::Greater => 1,
            },
        };
    }
    cmp_i64(a.pre.len() as i64, b.pre.len() as i64)
}

fn invalid(text: &str) -> Json {
    obj(vec![
        ("valid", Json::Bool(false)),
        ("error", Json::Str(format!("invalid version: {text}"))),
    ])
}

pub fn version_compare(a: &str, b: &str) -> Json {
    let (pa, pb) = match (parse_version(a), parse_version(b)) {
        (None, _) => return invalid(a),
        (_, None) => return invalid(b),
        (Some(pa), Some(pb)) => (pa, pb),
    };
    obj(vec![
        ("valid", Json::Bool(true)),
        ("cmp", Json::Int(compare_parsed(&pa, &pb))),
        ("a_normalized", Json::Str(pa.normalized)),
        ("b_normalized", Json::Str(pb.normalized)),
    ])
}

pub fn version_check(current: &str, latest: &str) -> Json {
    let (pc, pl) = match (parse_version(current), parse_version(latest)) {
        (None, _) => return invalid(current),
        (_, None) => return invalid(latest),
        (Some(pc), Some(pl)) => (pc, pl),
    };
    let cmp = compare_parsed(&pc, &pl);
    obj(vec![
        ("valid", Json::Bool(true)),
        ("cmp", Json::Int(cmp)),
        ("update_available", Json::Bool(cmp < 0)),
        ("current_normalized", Json::Str(pc.normalized)),
        ("latest_normalized", Json::Str(pl.normalized)),
    ])
}

// ---------- log aggregate ----------

const LEVELS: [&str; 6] = ["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL", "UNKNOWN"];

fn level_alias(word_upper: &str) -> Option<&'static str> {
    match word_upper {
        "DEBUG" => Some("DEBUG"),
        "INFO" => Some("INFO"),
        "WARN" | "WARNING" => Some("WARN"),
        "ERROR" | "ERR" => Some("ERROR"),
        "CRITICAL" | "FATAL" => Some("CRITICAL"),
        _ => None,
    }
}

/// First level word (word-boundary semantics) as (byte_start, byte_end, level).
fn find_level(text: &str) -> Option<(usize, usize, &'static str)> {
    let bytes = text.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_' {
            let start = i;
            while i < bytes.len() && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                i += 1;
            }
            let word = text[start..i].to_ascii_uppercase();
            if let Some(level) = level_alias(&word) {
                return Some((start, i, level));
            }
        } else {
            i += 1;
        }
    }
    None
}

/// ISO-like timestamp prefix: optional '[', YYYY-MM-DD, space/T, HH:MM:SS.
/// Returns (byte_end, date, "YYYY-MM-DD HH:MM:SS"). Digit shapes only,
/// no range validation (mirrors the reference regex).
fn find_ts(text: &str) -> Option<(usize, String, String)> {
    let b = text.as_bytes();
    let mut i = 0;
    if b.first() == Some(&b'[') {
        i = 1;
    }
    // positions relative to i: 0-3 year,4 '-',5-6 month,7 '-',8-9 day,
    // 10 sep,11-12 hh,13 ':',14-15 mm,16 ':',17-18 ss
    if b.len() < i + 19 {
        return None;
    }
    let digit = |pos: usize| b[i + pos].is_ascii_digit();
    let shape_ok = [0, 1, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 17, 18]
        .iter()
        .all(|&p| digit(p))
        && b[i + 4] == b'-'
        && b[i + 7] == b'-'
        && (b[i + 10] == b' ' || b[i + 10] == b'T')
        && b[i + 13] == b':'
        && b[i + 16] == b':';
    if !shape_ok {
        return None;
    }
    let date = text[i..i + 10].to_string();
    let clock = text[i + 11..i + 19].to_string();
    Some((i + 19, date.clone(), format!("{date} {clock}")))
}

fn strip_edge_chars(text: &str) -> &str {
    text.trim_matches(|c| matches!(c, ' ' | '\t' | '[' | ']' | '(' | ')' | ':' | '-'))
}

fn message_of(line: &str, ts_end: Option<usize>, has_level: bool) -> String {
    let mut text = match ts_end {
        Some(end) => &line[end..],
        None => line,
    };
    text = strip_edge_chars(text);
    let owned;
    if has_level {
        if let Some((start, end, _)) = find_level(text) {
            owned = format!("{} {}", &text[..start], &text[end..]);
            text = &owned;
        }
    }
    let collapsed = text.split_whitespace().collect::<Vec<_>>().join(" ");
    let trimmed = strip_edge_chars(&collapsed);
    trimmed.chars().take(120).collect()
}

pub fn log_aggregate(lines: &[String]) -> Json {
    let mut counts: BTreeMap<&'static str, i64> =
        LEVELS.iter().map(|l| (*l, 0)).collect();
    let mut by_date: BTreeMap<String, i64> = BTreeMap::new();
    let mut messages: BTreeMap<String, i64> = BTreeMap::new();
    let mut blank: i64 = 0;
    let mut first_ts: Option<String> = None;
    let mut last_ts: Option<String> = None;
    for line in lines {
        if line.trim().is_empty() {
            blank += 1;
            continue;
        }
        let stripped = line.trim();
        let ts = find_ts(stripped);
        if let Some((_, date, stamp)) = &ts {
            if first_ts.as_deref().is_none_or(|f| stamp.as_str() < f) {
                first_ts = Some(stamp.clone());
            }
            if last_ts.as_deref().is_none_or(|l| stamp.as_str() > l) {
                last_ts = Some(stamp.clone());
            }
            *by_date.entry(date.clone()).or_insert(0) += 1;
        }
        let level_found = find_level(line);
        let level = level_found.map(|(_, _, l)| l).unwrap_or("UNKNOWN");
        *counts.get_mut(level).unwrap() += 1;
        let message = message_of(stripped, ts.as_ref().map(|t| t.0), level_found.is_some());
        if !message.is_empty() {
            *messages.entry(message).or_insert(0) += 1;
        }
    }
    let mut top: Vec<(String, i64)> = messages.into_iter().collect();
    top.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    top.truncate(5);
    let errors = counts["ERROR"] + counts["CRITICAL"];
    obj(vec![
        ("total", Json::Int(lines.len() as i64)),
        ("blank", Json::Int(blank)),
        (
            "by_level",
            Json::Obj(
                LEVELS
                    .iter()
                    .map(|l| (l.to_string(), Json::Int(counts[l])))
                    .collect(),
            ),
        ),
        ("errors", Json::Int(errors)),
        (
            "first_ts",
            first_ts.map(Json::Str).unwrap_or(Json::Null),
        ),
        ("last_ts", last_ts.map(Json::Str).unwrap_or(Json::Null)),
        (
            "by_date",
            Json::Obj(
                by_date
                    .into_iter()
                    .map(|(d, n)| (d, Json::Int(n)))
                    .collect(),
            ),
        ),
        (
            "top_messages",
            Json::Arr(
                top.into_iter()
                    .map(|(message, count)| {
                        obj(vec![
                            ("message", Json::Str(message)),
                            ("count", Json::Int(count)),
                        ])
                    })
                    .collect(),
            ),
        ),
    ])
}
