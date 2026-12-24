//! Pure-logic port of the decision part of M_Bot
//! `scripts/oracle_traffic_guard.py` v3.9 (`check_traffic` +
//! `_safe_rate_limit`). No I/O, no execution: the caller (Python)
//! gathers inputs (vnstat bytes, chain state, tc state, persisted
//! state.json fields) and acts on the returned decision. On any
//! parse/schema error the binary exits non-zero with an explicit
//! error object so Python falls back to its own logic.
//!
//! Behaviour mirrored from the Python source:
//! - month rollover resets notified stages + streak state
//!   (`state.get("last_month") != current_month_str`)
//! - vnstat unhealthy: streak += 1, alert on streak==1 ("first") and
//!   every `escalate_after` (default 6) checks ("escalate"), and the
//!   over-limit decision is skipped entirely (P0-13: never trip on
//!   missing data / cumulative TX)
//! - over limit (`monthly_tx_gb >= monthly_limit_gb`, GiB = 1024^3):
//!   mode 0 block: chain unavailable -> log only; not already broken
//!   (v4 and v6) -> trip; already broken -> no-op
//!   mode 1 rate-limit: not already limited -> apply at safe rate
//!   any other mode (incl. 2): notify-only log
//! - tiered stage alerts: first stage in list order whose threshold
//!   is reached and not yet notified this month fires, then stops
//!   (one per check); stages are evaluated even when vnstat is
//!   unhealthy, exactly as in the Python flow
//! - `_safe_rate_limit`: only `<digits>(kbit|mbit|gbit)` passes,
//!   anything else falls back to "1600kbit"

pub mod json;

use json::Json;
use std::collections::BTreeMap;

pub const SCHEMA_VERSION: f64 = 1.0;
pub const DEFAULT_ESCALATE_AFTER: u64 = 6;
pub const FALLBACK_RATE_LIMIT: &str = "1600kbit";

#[derive(Debug, Clone, PartialEq)]
pub struct Stage {
    pub limit_gb: f64,
    pub title: String,
    pub sound: String,
}

#[derive(Debug, Clone)]
pub struct Input {
    pub monthly_tx_bytes: f64,
    pub monthly_limit_gb: f64,
    pub over_limit_mode: i64,
    pub rate_limit: String,
    pub vnstat_ok: bool,
    pub vnstat_no_data_streak: u64,
    pub vnstat_no_data_escalate_after: u64,
    pub chain_ok: bool,
    pub circuit_broken: bool,
    pub circuit_broken_v6: bool,
    pub rate_limited: bool,
    pub current_month: String,
    pub last_month: Option<String>,
    pub notified_stages: Vec<f64>,
    pub stages: Vec<Stage>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Action {
    None,
    TripCircuitBreaker,
    ApplyRateLimit,
    NotifyOnly,
    LogChainUnavailable,
}

impl Action {
    pub fn as_str(&self) -> &'static str {
        match self {
            Action::None => "none",
            Action::TripCircuitBreaker => "trip_circuit_breaker",
            Action::ApplyRateLimit => "apply_rate_limit",
            Action::NotifyOnly => "notify_only",
            Action::LogChainUnavailable => "log_chain_unavailable",
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum VnstatAlert {
    None,
    First,
    Escalate,
}

impl VnstatAlert {
    pub fn as_str(&self) -> &'static str {
        match self {
            VnstatAlert::None => "none",
            VnstatAlert::First => "first",
            VnstatAlert::Escalate => "escalate",
        }
    }
}

#[derive(Debug, Clone)]
pub struct Decision {
    pub monthly_tx_gb: f64,
    pub over_limit: bool,
    pub action: Action,
    pub safe_rate_limit: String,
    pub vnstat_streak: u64,
    pub vnstat_alert: VnstatAlert,
    pub skip_over_limit: bool,
    pub stage_alert: Option<Stage>,
    pub state_last_month: String,
    pub state_notified_stages: Vec<f64>,
    pub reason: String,
}

/// Mirror of Python `_safe_rate_limit`:
/// `re.fullmatch(r"[0-9]+(kbit|mbit|gbit)", RATE_LIMIT)`.
pub fn safe_rate_limit(rate: &str) -> String {
    for unit in ["kbit", "mbit", "gbit"] {
        if let Some(digits) = rate.strip_suffix(unit) {
            if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) {
                return rate.to_string();
            }
        }
    }
    FALLBACK_RATE_LIMIT.to_string()
}

pub fn decide(input: &Input) -> Decision {
    // Month rollover: Python replaces the whole state dict.
    let month_changed = input.last_month.as_deref() != Some(input.current_month.as_str());
    let mut notified: Vec<f64> = if month_changed {
        Vec::new()
    } else {
        input.notified_stages.clone()
    };
    let prev_streak = if month_changed {
        0
    } else {
        input.vnstat_no_data_streak
    };

    let monthly_tx_gb = input.monthly_tx_bytes / 1_073_741_824.0; // 1024^3

    // vnstat health / streak (P0-13).
    let (streak, vnstat_alert, skip_over_limit) = if input.vnstat_ok {
        (0, VnstatAlert::None, false)
    } else {
        let streak = prev_streak + 1;
        let escalate_after = if input.vnstat_no_data_escalate_after == 0 {
            DEFAULT_ESCALATE_AFTER
        } else {
            input.vnstat_no_data_escalate_after
        };
        let alert = if streak == 1 {
            VnstatAlert::First
        } else if streak % escalate_after == 0 {
            VnstatAlert::Escalate
        } else {
            VnstatAlert::None
        };
        (streak, alert, true)
    };

    let over_limit = input.vnstat_ok && monthly_tx_gb >= input.monthly_limit_gb;
    let safe_rate = safe_rate_limit(&input.rate_limit);
    let mut action = Action::None;
    let mut reason = String::new();
    if over_limit {
        match input.over_limit_mode {
            0 => {
                if !input.chain_ok {
                    action = Action::LogChainUnavailable;
                    reason = format!(
                        "over limit ({monthly_tx_gb:.2} GB >= {} GB) but iptables chain unavailable; cannot trip",
                        input.monthly_limit_gb
                    );
                } else if !input.circuit_broken && !input.circuit_broken_v6 {
                    action = Action::TripCircuitBreaker;
                    reason = format!(
                        "monthly tx {monthly_tx_gb:.2} GB reached hard cap {} GB",
                        input.monthly_limit_gb
                    );
                } else {
                    reason = "over limit but circuit already broken".to_string();
                }
            }
            1 => {
                if !input.rate_limited {
                    action = Action::ApplyRateLimit;
                    reason = format!(
                        "monthly tx {monthly_tx_gb:.2} GB reached hard cap {} GB; rate-limit to {safe_rate}",
                        input.monthly_limit_gb
                    );
                } else {
                    reason = "over limit but already rate-limited".to_string();
                }
            }
            _ => {
                action = Action::NotifyOnly;
                reason = format!(
                    "over limit ({monthly_tx_gb:.2} GB >= {} GB), notify-only mode",
                    input.monthly_limit_gb
                );
            }
        }
    }

    // Tiered stage alert: first matching, not-yet-notified stage only.
    let mut stage_alert = None;
    for stage in &input.stages {
        if monthly_tx_gb >= stage.limit_gb && !notified.contains(&stage.limit_gb) {
            notified.push(stage.limit_gb);
            stage_alert = Some(stage.clone());
            break;
        }
    }

    Decision {
        monthly_tx_gb,
        over_limit,
        action,
        safe_rate_limit: safe_rate,
        vnstat_streak: streak,
        vnstat_alert,
        skip_over_limit,
        stage_alert,
        state_last_month: input.current_month.clone(),
        state_notified_stages: notified,
        reason,
    }
}

// ---------- schema v1 wire format ----------

fn req_num(obj: &Json, key: &str) -> Result<f64, String> {
    obj.get(key)
        .and_then(Json::as_f64)
        .ok_or_else(|| format!("missing or non-numeric field '{key}'"))
}
fn opt_num(obj: &Json, key: &str, default: f64) -> Result<f64, String> {
    match obj.get(key) {
        None | Some(Json::Null) => Ok(default),
        Some(v) => v
            .as_f64()
            .ok_or_else(|| format!("field '{key}' must be a number")),
    }
}
fn opt_bool(obj: &Json, key: &str, default: bool) -> Result<bool, String> {
    match obj.get(key) {
        None | Some(Json::Null) => Ok(default),
        Some(v) => v
            .as_bool()
            .ok_or_else(|| format!("field '{key}' must be a boolean")),
    }
}
fn opt_str(obj: &Json, key: &str, default: &str) -> Result<String, String> {
    match obj.get(key) {
        None | Some(Json::Null) => Ok(default.to_string()),
        Some(v) => v
            .as_str()
            .map(str::to_string)
            .ok_or_else(|| format!("field '{key}' must be a string")),
    }
}

pub fn input_from_json(obj: &Json) -> Result<Input, String> {
    if !matches!(obj, Json::Obj(_)) {
        return Err("top-level input must be a JSON object".to_string());
    }
    let version = req_num(obj, "schema_version")?;
    if version != SCHEMA_VERSION {
        return Err(format!(
            "unsupported schema_version {version}, expected {SCHEMA_VERSION}"
        ));
    }
    let monthly_tx_bytes = req_num(obj, "monthly_tx_bytes")?;
    if monthly_tx_bytes < 0.0 || !monthly_tx_bytes.is_finite() {
        return Err("monthly_tx_bytes must be a finite number >= 0".to_string());
    }
    let monthly_limit_gb = opt_num(obj, "monthly_limit_gb", 200.0)?;
    if monthly_limit_gb <= 0.0 || !monthly_limit_gb.is_finite() {
        return Err("monthly_limit_gb must be a finite number > 0".to_string());
    }
    let over_limit_mode = opt_num(obj, "over_limit_mode", 0.0)? as i64;
    let streak = opt_num(obj, "vnstat_no_data_streak", 0.0)?;
    if streak < 0.0 {
        return Err("vnstat_no_data_streak must be >= 0".to_string());
    }
    let escalate = opt_num(
        obj,
        "vnstat_no_data_escalate_after",
        DEFAULT_ESCALATE_AFTER as f64,
    )?;
    if escalate < 0.0 {
        return Err("vnstat_no_data_escalate_after must be >= 0".to_string());
    }
    let current_month = opt_str(obj, "current_month", "")?;
    if current_month.is_empty() {
        return Err("missing field 'current_month' (YYYY-MM)".to_string());
    }
    let last_month = match obj.get("last_month") {
        None | Some(Json::Null) => None,
        Some(v) => Some(
            v.as_str()
                .ok_or_else(|| "field 'last_month' must be a string or null".to_string())?
                .to_string(),
        ),
    };
    let mut notified_stages = Vec::new();
    if let Some(arr) = obj.get("notified_stages") {
        for item in arr
            .as_arr()
            .ok_or_else(|| "field 'notified_stages' must be an array".to_string())?
        {
            notified_stages.push(
                item.as_f64()
                    .ok_or_else(|| "notified_stages entries must be numbers".to_string())?,
            );
        }
    }
    let mut stages = Vec::new();
    if let Some(arr) = obj.get("stages") {
        for item in arr
            .as_arr()
            .ok_or_else(|| "field 'stages' must be an array".to_string())?
        {
            stages.push(Stage {
                limit_gb: req_num(item, "limit_gb")?,
                title: opt_str(item, "title", "")?,
                sound: opt_str(item, "sound", "")?,
            });
        }
    }
    Ok(Input {
        monthly_tx_bytes,
        monthly_limit_gb,
        over_limit_mode,
        rate_limit: opt_str(obj, "rate_limit", FALLBACK_RATE_LIMIT)?,
        vnstat_ok: opt_bool(obj, "vnstat_ok", true)?,
        vnstat_no_data_streak: streak as u64,
        vnstat_no_data_escalate_after: escalate as u64,
        chain_ok: opt_bool(obj, "chain_ok", true)?,
        circuit_broken: opt_bool(obj, "circuit_broken", false)?,
        circuit_broken_v6: opt_bool(obj, "circuit_broken_v6", false)?,
        rate_limited: opt_bool(obj, "rate_limited", false)?,
        current_month,
        last_month,
        notified_stages,
        stages,
    })
}

fn round3(x: f64) -> f64 {
    (x * 1000.0).round() / 1000.0
}

pub fn decision_to_json(d: &Decision, vnstat_ok: bool) -> Json {
    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    root.insert("ok".into(), Json::Bool(true));
    root.insert("monthly_tx_gb".into(), Json::Num(d.monthly_tx_gb));
    root.insert("over_limit".into(), Json::Bool(d.over_limit));
    root.insert("action".into(), Json::Str(d.action.as_str().into()));
    root.insert(
        "safe_rate_limit".into(),
        Json::Str(d.safe_rate_limit.clone()),
    );
    root.insert("reason".into(), Json::Str(d.reason.clone()));

    let mut vnstat = BTreeMap::new();
    vnstat.insert("ok".into(), Json::Bool(vnstat_ok));
    vnstat.insert("no_data_streak".into(), Json::Num(d.vnstat_streak as f64));
    vnstat.insert(
        "alert".into(),
        Json::Str(d.vnstat_alert.as_str().into()),
    );
    vnstat.insert("skip_over_limit".into(), Json::Bool(d.skip_over_limit));
    root.insert("vnstat".into(), Json::Obj(vnstat));

    match &d.stage_alert {
        Some(s) => {
            let mut m = BTreeMap::new();
            m.insert("limit_gb".into(), Json::Num(s.limit_gb));
            m.insert("title".into(), Json::Str(s.title.clone()));
            m.insert("sound".into(), Json::Str(s.sound.clone()));
            root.insert("stage_alert".into(), Json::Obj(m));
        }
        None => {
            root.insert("stage_alert".into(), Json::Null);
        }
    }

    let mut state = BTreeMap::new();
    state.insert(
        "last_month".into(),
        Json::Str(d.state_last_month.clone()),
    );
    state.insert(
        "notified_stages".into(),
        Json::Arr(d.state_notified_stages.iter().map(|n| Json::Num(*n)).collect()),
    );
    state.insert(
        "vnstat_no_data_streak".into(),
        Json::Num(d.vnstat_streak as f64),
    );
    state.insert(
        "monthly_tx_gb".into(),
        Json::Num(round3(d.monthly_tx_gb)),
    );
    state.insert("vnstat_ok".into(), Json::Bool(vnstat_ok));
    root.insert("state".into(), Json::Obj(state));

    Json::Obj(root)
}

pub fn error_json(message: &str) -> Json {
    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    root.insert("ok".into(), Json::Bool(false));
    root.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(root)
}

/// Full stdin->stdout transform. Err carries the error object text.
pub fn run(input_text: &str) -> Result<String, String> {
    let parsed = json::parse(input_text).map_err(|e| e.to_string())?;
    let input = input_from_json(&parsed)?;
    let vnstat_ok = input.vnstat_ok;
    let decision = decide(&input);
    Ok(json::to_string(&decision_to_json(&decision, vnstat_ok)))
}
