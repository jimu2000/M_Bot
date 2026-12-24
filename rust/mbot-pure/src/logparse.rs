//! Log parsing / aggregation — pure text logic.
//! Formats aligned with existing code:
//! - Bot log lines: `tgbot/bot.py` logging format
//!   `"%(asctime)s %(levelname)s %(name)s: %(message)s"`
//!   (asctime default `YYYY-MM-DD HH:MM:SS,mmm`).
//! - `read_log_tail` (handlers_extra): last N lines, default 30.
//! - DD progress log `/root/mbot-dd.log`: last non-empty line,
//!   `"SHA256 ok"` means download+verify done (`_read_dd_progress`).
//! - DD failed marker: first content must start with `DD_FAILED:`
//!   (`_read_dd_failed_marker`).

use std::collections::BTreeMap;

pub const LOG_TAIL_LINES: usize = 30;
pub const DD_FAILED_MARKER_PREFIX: &str = "DD_FAILED:";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LogEntry {
    pub timestamp: String,
    pub level: String,
    pub logger: String,
    pub message: String,
}

const LEVELS: [&str; 5] = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];

/// Parse one bot log line; None if it does not match the format
/// (continuation lines of tracebacks etc. are not entries).
pub fn parse_log_line(line: &str) -> Option<LogEntry> {
    // "2026-12-24 12:00:00,123 INFO tgbot.bot: message"
    let (date, rest) = line.split_once(' ')?;
    if date.len() != 10 || date.as_bytes().get(4) != Some(&b'-') {
        return None;
    }
    let (time, rest) = rest.split_once(' ')?;
    if !time.contains(':') {
        return None;
    }
    let (level, rest) = rest.split_once(' ')?;
    if !LEVELS.contains(&level) {
        return None;
    }
    let (logger, message) = rest.split_once(": ")?;
    if logger.is_empty() || logger.contains(' ') {
        return None;
    }
    Some(LogEntry {
        timestamp: format!("{date} {time}"),
        level: level.to_string(),
        logger: logger.to_string(),
        message: message.to_string(),
    })
}

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct LogSummary {
    pub total_lines: usize,
    pub parsed_entries: usize,
    pub by_level: BTreeMap<String, usize>,
    pub by_logger: BTreeMap<String, usize>,
    pub error_messages: Vec<String>,
    pub first_timestamp: Option<String>,
    pub last_timestamp: Option<String>,
}

/// Aggregate a whole log text. Unparsed lines are counted in
/// total_lines only (never guessed into a level).
pub fn summarize_log(text: &str) -> LogSummary {
    let mut s = LogSummary::default();
    for line in text.lines() {
        s.total_lines += 1;
        if let Some(e) = parse_log_line(line) {
            s.parsed_entries += 1;
            *s.by_level.entry(e.level.clone()).or_default() += 1;
            *s.by_logger.entry(e.logger.clone()).or_default() += 1;
            if e.level == "ERROR" || e.level == "CRITICAL" {
                s.error_messages.push(e.message.clone());
            }
            if s.first_timestamp.is_none() {
                s.first_timestamp = Some(e.timestamp.clone());
            }
            s.last_timestamp = Some(e.timestamp);
        }
    }
    s
}

/// `read_log_tail` semantics on already-read content: last `lines`
/// lines joined verbatim (Python readlines join keeps newlines).
pub fn log_tail(text: &str, lines: usize) -> String {
    if lines == 0 {
        return String::new();
    }
    let all: Vec<&str> = text.split_inclusive('\n').collect();
    let start = all.len().saturating_sub(lines);
    all[start..].concat()
}

/// DD progress: last non-empty stripped line + SHA256-ok flag
/// (mirrors `_read_dd_progress` return/early-exit condition).
pub fn dd_progress(text: &str) -> (String, bool) {
    let last = text
        .lines()
        .map(|l| l.trim())
        .filter(|l| !l.is_empty())
        .last()
        .unwrap_or("")
        .to_string();
    let ok = last.contains("SHA256 ok");
    (last, ok)
}

/// DD failed marker content, or None (mirrors `_read_dd_failed_marker`
/// text check; SSH reading stays in the execution layer).
pub fn dd_failed_marker(text: &str) -> Option<String> {
    let t = text.trim();
    if t.starts_with(DD_FAILED_MARKER_PREFIX) {
        Some(t.to_string())
    } else {
        None
    }
}
