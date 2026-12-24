//! Version check — pure comparison logic.
//! Existing behaviour aligned:
//! - VERSION file read: `tgbot.handlers_menu.read_panel_version`
//!   (strip, empty/missing -> "未知") and `web.routes.pages._read_app_version`
//!   (strip, missing -> "").
//! - `install.sh` auto-upgrade: update iff local HEAD != pinned tag
//!   commit; empty remote -> skip (unknown), never "update".
//! - nginx check uses `dpkg --compare-versions candidate gt installed`;
//!   `compare_versions` provides the dotted-numeric equivalent for
//!   M.Bot-style versions (e.g. "3.8", "2.43.33", optional leading v).

use std::cmp::Ordering;

/// Parse "v2.43.33" / "3.8" / "1" into numeric components.
/// Returns None on empty/non-numeric components (fail-closed: caller
/// treats unparseable as unknown, mirroring skip-on-unknown).
pub fn parse_version(s: &str) -> Option<Vec<u64>> {
    let t = s.trim().strip_prefix('v').unwrap_or(s.trim());
    if t.is_empty() {
        return None;
    }
    t.split('.')
        .map(|p| {
            if p.is_empty() || !p.bytes().all(|b| b.is_ascii_digit()) {
                None
            } else {
                p.parse::<u64>().ok()
            }
        })
        .collect()
}

/// Dotted-numeric comparison; missing components count as 0
/// ("3.8" == "3.8.0", "2.43.33" > "2.43.9").
pub fn compare_versions(a: &str, b: &str) -> Option<Ordering> {
    let (a, b) = (parse_version(a)?, parse_version(b)?);
    for i in 0..a.len().max(b.len()) {
        match a.get(i).unwrap_or(&0).cmp(b.get(i).unwrap_or(&0)) {
            Ordering::Equal => continue,
            o => return Some(o),
        }
    }
    Some(Ordering::Equal)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UpdateStatus {
    UpToDate,
    UpdateAvailable,
    /// Either side unparseable/empty: skip, do not upgrade
    /// (mirrors install.sh remote-missing skip).
    Unknown,
}

pub fn check_update(current: &str, latest: &str) -> UpdateStatus {
    match compare_versions(latest, current) {
        Some(Ordering::Greater) => UpdateStatus::UpdateAvailable,
        Some(_) => UpdateStatus::UpToDate,
        None => UpdateStatus::Unknown,
    }
}

/// install.sh HEAD-vs-pinned-tag decision.
pub fn head_update_available(local_head: &str, remote_head: &str) -> UpdateStatus {
    if remote_head.trim().is_empty() || local_head.trim().is_empty() {
        return UpdateStatus::Unknown;
    }
    if local_head.trim() != remote_head.trim() {
        UpdateStatus::UpdateAvailable
    } else {
        UpdateStatus::UpToDate
    }
}

/// `read_panel_version` semantics on already-read content:
/// None (read failed) or blank -> "未知".
pub fn panel_version(content: Option<&str>) -> String {
    match content.map(|c| c.trim()) {
        Some(v) if !v.is_empty() => v.to_string(),
        _ => "未知".to_string(),
    }
}

/// `_read_app_version` semantics: None/blank -> "".
pub fn app_version(content: Option<&str>) -> String {
    content.map(|c| c.trim().to_string()).unwrap_or_default()
}
