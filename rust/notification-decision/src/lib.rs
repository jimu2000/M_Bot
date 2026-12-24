//! Pure-logic notification decision for M_Bot. No sending, no I/O,
//! no secrets: caller passes presence/length flags only and acts on
//! the decision (and must release the reservation if every send
//! fails, mirroring web/auth.py reserve_send/release_send).
//!
//! Extracted spec (see ../../SPEC.md):
//! - tgbot/notify.py: TG+Bark independent; unconfigured channel is a
//!   silent skip (error text contains 未配置/未开启), whitelist-external
//!   chat_id is a real error; empty whitelist denies everyone;
//!   pin only after TG success (here: pin && telegram eligible).
//! - tgbot/bark.py: enabled gate, url + 32-char key gate, group
//!   default "m-bot", level "active", duplicate-title body strip.
//! - handlers_extra _is_duplicate_switch: same key within 5s = dup
//!   (strictly < window; first arrival records).
//! - web/auth.py reserve_send: cooldown 60s (remaining truncated
//!   via int()), then fixed-window hourly 10 / daily 30
//!   (epoch // 3600, // 86400), retry = int(window_end-now)+1;
//!   order cooldown -> hourly -> daily; reserve before send.
//! - tgbot/monitoring.py: optional 24h trigger cooldown
//!   ((now-last) < cooldown suppresses), caller sets seconds.

pub mod json;
use json::Json;
use std::collections::BTreeMap;

pub const SCHEMA_VERSION: f64 = 1.0;

#[derive(Debug, Clone)]
pub struct Input {
    pub now: f64,
    pub triggered: bool,
    pub event_key: String,
    pub title: String,
    pub body: String,
    pub group: String,
    pub pin: bool,
    pub telegram_token_present: bool,
    pub telegram_chat_id: Option<Json>,
    pub allowed_chat_ids: Vec<Json>,
    pub bark_enabled: bool,
    pub bark_url_present: bool,
    pub bark_key_len: i64,
    pub last_dedup_key: Option<String>,
    pub last_dedup_ts: Option<f64>,
    pub last_sent_ts: Option<f64>,
    pub hour_window: i64,
    pub hour_count: i64,
    pub day_window: i64,
    pub day_count: i64,
    pub last_triggered_ts: Option<f64>,
    pub trigger_cooldown_seconds: f64,
    pub dedup_window_seconds: f64,
    pub cooldown_seconds: f64,
    pub hourly_limit: i64,
    pub daily_limit: i64,
}

fn parse_chat_id(v: &Json) -> Option<i64> {
    match v {
        Json::Num(n) if n.is_finite() && n.fract() == 0.0 => Some(*n as i64),
        Json::Str(s) => {
            let t = s.trim();
            let digits = t.strip_prefix(['+', '-']).unwrap_or(t);
            if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
                None
            } else {
                t.parse::<i64>().ok()
            }
        }
        _ => None,
    }
}

pub fn strip_duplicate_title(title: &str, body: &str) -> String {
    if title.is_empty() {
        return body.to_string();
    }
    let prefix = format!("{title}\n");
    body.strip_prefix(&prefix).unwrap_or(body).to_string()
}

fn channel(action: &str, reason: &str, error_class: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("action".into(), Json::Str(action.into()));
    m.insert("reason_code".into(), Json::Str(reason.into()));
    m.insert("error_class".into(), Json::Str(error_class.into()));
    Json::Obj(m)
}

pub fn decide(inp: &Input) -> Json {
    let hour_window = (inp.now / 3600.0).floor() as i64;
    let day_window = (inp.now / 86400.0).floor() as i64;
    let hour_count = if inp.hour_window == hour_window { inp.hour_count } else { 0 };
    let day_count = if inp.day_window == day_window { inp.day_count } else { 0 };

    // Channel eligibility (notify.py / bark.py), evaluated always so
    // caller can log why a suppressed event would not have sent.
    let (tg_action, tg_reason, tg_err) = if !inp.telegram_token_present
        || inp.telegram_chat_id.is_none()
    {
        ("skip", "not_configured", "not_configured")
    } else {
        let chat = inp.telegram_chat_id.as_ref().and_then(parse_chat_id);
        let allowed = chat.is_some()
            && inp.allowed_chat_ids.iter().filter_map(parse_chat_id).any(|a| Some(a) == chat);
        if allowed {
            ("send", "eligible", "none")
        } else {
            ("skip", "chat_not_whitelisted", "blocked")
        }
    };
    let (bark_action, bark_reason, bark_err) = if !inp.bark_enabled {
        ("skip", "not_enabled", "not_configured")
    } else if !inp.bark_url_present || inp.bark_key_len != 32 {
        ("skip", "not_configured", "not_configured")
    } else {
        ("send", "eligible", "none")
    };

    let mut reason = "send";
    let mut retry: i64 = 0;
    if !inp.triggered {
        reason = "not_triggered";
    } else if inp.trigger_cooldown_seconds > 0.0 {
        if let Some(last) = inp.last_triggered_ts {
            if inp.now - last < inp.trigger_cooldown_seconds {
                reason = "trigger_cooldown";
                retry = ((inp.trigger_cooldown_seconds - (inp.now - last)).ceil() as i64).max(1);
            }
        }
    }
    if reason == "send"
        && inp.dedup_window_seconds > 0.0
        && !inp.event_key.is_empty()
        && inp.last_dedup_key.as_deref() == Some(inp.event_key.as_str())
    {
        if let Some(last) = inp.last_dedup_ts {
            if inp.now - last < inp.dedup_window_seconds {
                reason = "duplicate";
                retry = ((inp.dedup_window_seconds - (inp.now - last)).ceil() as i64).max(1);
            }
        }
    }
    if reason == "send" {
        if let Some(last) = inp.last_sent_ts {
            // auth.py: remaining = int(cooldown - (now-last)); >0 blocks.
            let remaining = (inp.cooldown_seconds - (inp.now - last)) as i64;
            if remaining > 0 {
                reason = "cooldown";
                retry = remaining;
            }
        }
    }
    if reason == "send" && hour_count >= inp.hourly_limit {
        reason = "hourly_limit";
        retry = (((hour_window + 1) as f64 * 3600.0 - inp.now) as i64 + 1).max(1);
    }
    if reason == "send" && day_count >= inp.daily_limit {
        reason = "daily_limit";
        retry = (((day_window + 1) as f64 * 86400.0 - inp.now) as i64 + 1).max(1);
    }
    let any_eligible = tg_action == "send" || bark_action == "send";
    if reason == "send" && !any_eligible {
        reason = "no_eligible_channel";
    }
    let send = reason == "send";

    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    root.insert("ok".into(), Json::Bool(true));
    root.insert("decision".into(), Json::Str(if send { "send" } else { "suppress" }.into()));
    root.insert("reason_code".into(), Json::Str(reason.into()));
    root.insert("retry_after_seconds".into(), Json::Num(retry as f64));
    let mut channels = BTreeMap::new();
    channels.insert("telegram".into(), channel(
        if send { tg_action } else { "skip" },
        if send { tg_reason } else if tg_action == "send" { "suppressed" } else { tg_reason },
        tg_err));
    channels.insert("bark".into(), channel(
        if send { bark_action } else { "skip" },
        if send { bark_reason } else if bark_action == "send" { "suppressed" } else { bark_reason },
        bark_err));
    root.insert("channels".into(), Json::Obj(channels));

    if send {
        let mut p = BTreeMap::new();
        p.insert("telegram_text".into(), Json::Str(format!("{}\n\n{}", inp.title, inp.body)));
        p.insert("bark_title".into(), Json::Str(inp.title.clone()));
        p.insert("bark_body".into(), Json::Str(strip_duplicate_title(&inp.title, &inp.body)));
        p.insert("bark_group".into(), Json::Str(inp.group.clone()));
        p.insert("bark_level".into(), Json::Str("active".into()));
        p.insert("pin".into(), Json::Bool(inp.pin && tg_action == "send"));
        root.insert("payload".into(), Json::Obj(p));
    } else {
        root.insert("payload".into(), Json::Null);
    }

    let mut reservation = BTreeMap::new();
    reservation.insert("consumed".into(), Json::Bool(send));
    reservation.insert("release_on_failure".into(), Json::Bool(send));
    root.insert("reservation".into(), Json::Obj(reservation));

    // Next state: reservation consumes cooldown+counts and records
    // dedup/trigger only on send; suppressed events change nothing
    // (window fields normalised so caller can persist as-is).
    let mut state = BTreeMap::new();
    state.insert("last_dedup_key".into(), if send && !inp.event_key.is_empty() {
        Json::Str(inp.event_key.clone())
    } else {
        inp.last_dedup_key.clone().map(Json::Str).unwrap_or(Json::Null)
    });
    state.insert("last_dedup_ts".into(), if send && !inp.event_key.is_empty() {
        Json::Num(inp.now)
    } else {
        inp.last_dedup_ts.map(Json::Num).unwrap_or(Json::Null)
    });
    state.insert("last_sent_ts".into(), if send {
        Json::Num(inp.now)
    } else {
        inp.last_sent_ts.map(Json::Num).unwrap_or(Json::Null)
    });
    state.insert("hour_window".into(), Json::Num(hour_window as f64));
    state.insert("hour_count".into(), Json::Num((hour_count + i64::from(send)) as f64));
    state.insert("day_window".into(), Json::Num(day_window as f64));
    state.insert("day_count".into(), Json::Num((day_count + i64::from(send)) as f64));
    state.insert("last_triggered_ts".into(), if send {
        Json::Num(inp.now)
    } else {
        inp.last_triggered_ts.map(Json::Num).unwrap_or(Json::Null)
    });
    root.insert("next_state".into(), Json::Obj(state));
    Json::Obj(root)
}

// ---------- schema v1 wire format ----------
fn req_num(o: &Json, k: &str) -> Result<f64, String> {
    o.get(k).and_then(Json::as_f64).ok_or_else(|| format!("missing or non-numeric field '{k}'"))
}
fn opt_num(o: &Json, k: &str, d: f64) -> Result<f64, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(d),
        Some(v) => v.as_f64().ok_or_else(|| format!("field '{k}' must be a number")),
    }
}
fn opt_int(o: &Json, k: &str, d: i64) -> Result<i64, String> {
    let v = opt_num(o, k, d as f64)?;
    if v.fract() != 0.0 || v < 0.0 {
        return Err(format!("field '{k}' must be an integer >= 0"));
    }
    Ok(v as i64)
}
fn opt_bool(o: &Json, k: &str, d: bool) -> Result<bool, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(d),
        Some(v) => v.as_bool().ok_or_else(|| format!("field '{k}' must be a boolean")),
    }
}
fn opt_str(o: &Json, k: &str, d: &str) -> Result<String, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(d.to_string()),
        Some(v) => v.as_str().map(str::to_string).ok_or_else(|| format!("field '{k}' must be a string")),
    }
}
fn opt_ts(o: &Json, k: &str) -> Result<Option<f64>, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(None),
        Some(v) => v.as_f64().map(Some).ok_or_else(|| format!("field '{k}' must be a number or null")),
    }
}
fn nonneg(v: f64, k: &str) -> Result<f64, String> {
    if v.is_finite() && v >= 0.0 { Ok(v) } else { Err(format!("field '{k}' must be finite and >= 0")) }
}

pub fn input_from_json(o: &Json) -> Result<Input, String> {
    if !matches!(o, Json::Obj(_)) {
        return Err("top-level input must be a JSON object".into());
    }
    let version = req_num(o, "schema_version")?;
    if version != SCHEMA_VERSION {
        return Err(format!("unsupported schema_version {version}, expected {SCHEMA_VERSION}"));
    }
    let now = nonneg(req_num(o, "now")?, "now")?;
    let allowed_chat_ids = match o.get("allowed_chat_ids") {
        None | Some(Json::Null) => Vec::new(),
        Some(v) => v.as_arr().cloned().ok_or_else(|| "field 'allowed_chat_ids' must be an array".to_string())?,
    };
    let last_dedup_key = match o.get("last_dedup_key") {
        None | Some(Json::Null) => None,
        Some(v) => Some(v.as_str().ok_or_else(|| "field 'last_dedup_key' must be a string or null".to_string())?.to_string()),
    };
    Ok(Input {
        now,
        triggered: opt_bool(o, "triggered", true)?,
        event_key: opt_str(o, "event_key", "")?,
        title: opt_str(o, "title", "")?,
        body: opt_str(o, "body", "")?,
        group: opt_str(o, "group", "m-bot")?,
        pin: opt_bool(o, "pin", false)?,
        telegram_token_present: opt_bool(o, "telegram_token_present", false)?,
        telegram_chat_id: match o.get("telegram_chat_id") {
            None | Some(Json::Null) => None,
            Some(v) => Some(v.clone()),
        },
        allowed_chat_ids,
        bark_enabled: opt_bool(o, "bark_enabled", false)?,
        bark_url_present: opt_bool(o, "bark_url_present", false)?,
        bark_key_len: opt_int(o, "bark_key_len", 0)?,
        last_dedup_key,
        last_dedup_ts: opt_ts(o, "last_dedup_ts")?,
        last_sent_ts: opt_ts(o, "last_sent_ts")?,
        hour_window: opt_num(o, "hour_window", -1.0)? as i64,
        hour_count: opt_int(o, "hour_count", 0)?,
        day_window: opt_num(o, "day_window", -1.0)? as i64,
        day_count: opt_int(o, "day_count", 0)?,
        last_triggered_ts: opt_ts(o, "last_triggered_ts")?,
        trigger_cooldown_seconds: nonneg(opt_num(o, "trigger_cooldown_seconds", 0.0)?, "trigger_cooldown_seconds")?,
        dedup_window_seconds: nonneg(opt_num(o, "dedup_window_seconds", 5.0)?, "dedup_window_seconds")?,
        cooldown_seconds: nonneg(opt_num(o, "cooldown_seconds", 60.0)?, "cooldown_seconds")?,
        hourly_limit: opt_int(o, "hourly_limit", 10)?,
        daily_limit: opt_int(o, "daily_limit", 30)?,
    })
}

pub fn error_json(message: &str) -> Json {
    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    root.insert("ok".into(), Json::Bool(false));
    root.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(root)
}

pub fn run(input_text: &str) -> Result<String, String> {
    let parsed = json::parse(input_text).map_err(|e| e.to_string())?;
    let input = input_from_json(&parsed)?;
    Ok(json::to_string(&decide(&input)))
}
