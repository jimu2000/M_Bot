//! Pure-logic auth guard for M_Bot: login/reauth lockout state
//! transitions + session validity/TTL. No DB, no I/O, no secrets:
//! caller loads rows, passes them in, persists `next_state`
//! (null = delete row / no row), and acts on the decision.
//!
//! Extracted spec (see ../../SPEC.md), web/auth.py + web/config.py:
//! - LoginGuard: username dim + IP dim, threshold 5, lock minutes
//!   min(base * 2^lock_level, max) = 1,2,4,8,16,30,30...; while a
//!   dim is locked further failures are NOT counted (no extension);
//!   on lock, failures reset to 0 and lock_level += 1.
//! - remaining = max over dims of int(locked_until - now), floored
//!   at 0 (truncation: 0.5s left -> 0 -> not locked, verbatim).
//! - record_success: login scope deletes ONLY username dim (IP dim
//!   survives); reauth scope deletes both dims.
//! - Keys: login username / "__ip__:<ip>"; reauth
//!   "__reauth__:<username>" / "__reauth__:ip:<ip>".
//! - SessionStore.get: no token / no row -> invalid, no delete;
//!   expires <= now or password_version mismatch -> invalid + delete.
//! - TTL: remember-me 30 days else 12 hours (config defaults).

pub mod json;
use json::Json;
use std::collections::BTreeMap;

pub const SCHEMA_VERSION: f64 = 1.0;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct GuardState {
    pub failures: i64,
    pub locked_until: f64,
    pub lock_level: i64,
}

#[derive(Debug, Clone)]
pub struct Input {
    pub now: f64,
    pub op: String,    // guard_check|guard_failure|guard_success|session_check|session_ttl
    pub scope: String, // login|reauth
    pub username: String,
    pub ip: Option<String>,
    pub user_state: Option<GuardState>,
    pub ip_state: Option<GuardState>,
    pub threshold: i64,
    pub base_minutes: f64,
    pub max_minutes: f64,
    pub token_present: bool,
    pub session_exists: bool,
    pub session_username: String,
    pub session_expires: f64,
    pub session_password_version: i64,
    pub current_password_version: i64,
    pub remember_me: bool,
    pub session_expire_hours: f64,
    pub remember_me_days: f64,
}

pub fn guard_keys(scope: &str, username: &str, ip: Option<&str>) -> Vec<String> {
    let mut keys = if scope == "reauth" {
        vec![format!("__reauth__:{username}")]
    } else {
        vec![username.to_string()]
    };
    if let Some(ip) = ip.filter(|s| !s.is_empty()) {
        keys.push(if scope == "reauth" {
            format!("__reauth__:ip:{ip}")
        } else {
            format!("__ip__:{ip}")
        });
    }
    keys
}

fn remaining_one(state: Option<GuardState>, now: f64) -> i64 {
    match state {
        // int() truncation toward zero, as in Python.
        Some(s) => (s.locked_until - now) as i64,
        None => 0,
    }
}

pub fn remaining_seconds(inp: &Input) -> i64 {
    let mut r = remaining_one(inp.user_state, inp.now);
    if inp.ip.as_deref().is_some_and(|s| !s.is_empty()) {
        r = r.max(remaining_one(inp.ip_state, inp.now));
    }
    r.max(0)
}

/// One dim of record_failure. Returns (next_state, lock_minutes_applied).
/// Locked dims are returned unchanged (caller need not rewrite).
fn failure_one(
    state: Option<GuardState>,
    now: f64,
    threshold: i64,
    base_minutes: f64,
    max_minutes: f64,
) -> (Option<GuardState>, f64) {
    let mut s = state.unwrap_or(GuardState { failures: 0, locked_until: 0.0, lock_level: 0 });
    if s.locked_until > now {
        return (state, 0.0);
    }
    s.failures += 1;
    let mut minutes = 0.0;
    if s.failures >= threshold {
        minutes = (base_minutes * 2f64.powi(s.lock_level.min(62) as i32)).min(max_minutes);
        s.locked_until = now + minutes * 60.0;
        s.lock_level += 1;
        s.failures = 0;
    }
    (Some(s), minutes)
}

fn state_json(s: Option<GuardState>) -> Json {
    match s {
        None => Json::Null,
        Some(s) => {
            let mut m = BTreeMap::new();
            m.insert("failures".into(), Json::Num(s.failures as f64));
            m.insert("locked_until".into(), Json::Num(s.locked_until));
            m.insert("lock_level".into(), Json::Num(s.lock_level as f64));
            Json::Obj(m)
        }
    }
}

pub fn decide(inp: &Input) -> Json {
    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    root.insert("ok".into(), Json::Bool(true));
    root.insert("op".into(), Json::Str(inp.op.clone()));

    match inp.op.as_str() {
        "session_check" => {
            let (valid, reason, delete) = if !inp.token_present {
                (false, "no_token", false)
            } else if !inp.session_exists {
                (false, "not_found", false)
            } else if inp.session_expires <= inp.now {
                (false, "expired", true)
            } else if inp.session_password_version != inp.current_password_version {
                (false, "password_version_mismatch", true)
            } else {
                (true, "valid", false)
            };
            root.insert("valid".into(), Json::Bool(valid));
            root.insert("reason_code".into(), Json::Str(reason.into()));
            root.insert("delete_session".into(), Json::Bool(delete));
            root.insert(
                "username".into(),
                if valid { Json::Str(inp.session_username.clone()) } else { Json::Null },
            );
        }
        "session_ttl" => {
            // int(days*24*3600) / int(hours*3600), as routes/auth.py.
            let ttl = if inp.remember_me {
                (inp.remember_me_days * 24.0 * 3600.0) as i64
            } else {
                (inp.session_expire_hours * 3600.0) as i64
            };
            root.insert("ttl_seconds".into(), Json::Num(ttl as f64));
            root.insert("expires_at".into(), Json::Num(inp.now + ttl as f64));
            root.insert("remember_me".into(), Json::Bool(inp.remember_me));
        }
        _ => {
            // guard_* ops
            let keys = guard_keys(&inp.scope, &inp.username, inp.ip.as_deref());
            root.insert(
                "keys".into(),
                Json::Arr(keys.into_iter().map(Json::Str).collect()),
            );
            let has_ip = inp.ip.as_deref().is_some_and(|s| !s.is_empty());
            let (next_user, next_ip, reason, lock_minutes) = match inp.op.as_str() {
                "guard_failure" => {
                    let (u, um) = failure_one(
                        inp.user_state, inp.now, inp.threshold,
                        inp.base_minutes, inp.max_minutes);
                    let (i, im) = if has_ip {
                        failure_one(inp.ip_state, inp.now, inp.threshold,
                                    inp.base_minutes, inp.max_minutes)
                    } else {
                        (inp.ip_state, 0.0)
                    };
                    let reason = if um > 0.0 || im > 0.0 {
                        "locked_now"
                    } else if inp.user_state.is_some_and(|s| s.locked_until > inp.now)
                        && (!has_ip || inp.ip_state.is_some_and(|s| s.locked_until > inp.now))
                    {
                        "already_locked_not_counted"
                    } else {
                        "failure_recorded"
                    };
                    (u, i, reason, um.max(im))
                }
                "guard_success" => {
                    // login: IP dim survives; reauth: both deleted.
                    let i = if inp.scope == "reauth" { None } else { inp.ip_state };
                    (None, i, "cleared", 0.0)
                }
                _ => (inp.user_state, inp.ip_state, "check", 0.0),
            };
            // Remaining/locked reflect the NEXT state for failure and
            // success, current state for check (same computation).
            let mut probe = inp.clone();
            probe.user_state = next_user;
            probe.ip_state = next_ip;
            let remaining = remaining_seconds(&probe);
            root.insert("locked".into(), Json::Bool(remaining > 0));
            root.insert("remaining_seconds".into(), Json::Num(remaining as f64));
            root.insert("reason_code".into(), Json::Str(reason.into()));
            root.insert("lock_minutes_applied".into(), Json::Num(lock_minutes));
            let mut state = BTreeMap::new();
            state.insert("user_state".into(), state_json(next_user));
            state.insert("ip_state".into(), state_json(next_ip));
            root.insert("next_state".into(), Json::Obj(state));
        }
    }
    Json::Obj(root)
}

// ---------- schema v1 wire format ----------
fn req_num(o: &Json, k: &str) -> Result<f64, String> {
    o.get(k).and_then(Json::as_f64)
        .ok_or_else(|| format!("missing or non-numeric field '{k}'"))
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
        Some(v) => v.as_str().map(str::to_string)
            .ok_or_else(|| format!("field '{k}' must be a string")),
    }
}
fn nonneg(v: f64, k: &str) -> Result<f64, String> {
    if v.is_finite() && v >= 0.0 {
        Ok(v)
    } else {
        Err(format!("field '{k}' must be finite and >= 0"))
    }
}
fn opt_state(o: &Json, k: &str) -> Result<Option<GuardState>, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(None),
        Some(v @ Json::Obj(_)) => Ok(Some(GuardState {
            failures: opt_int(v, "failures", 0)?,
            locked_until: nonneg(opt_num(v, "locked_until", 0.0)?, "locked_until")?,
            lock_level: opt_int(v, "lock_level", 0)?,
        })),
        Some(_) => Err(format!("field '{k}' must be an object or null")),
    }
}

pub fn input_from_json(o: &Json) -> Result<Input, String> {
    if !matches!(o, Json::Obj(_)) {
        return Err("top-level input must be a JSON object".into());
    }
    let version = req_num(o, "schema_version")?;
    if version != SCHEMA_VERSION {
        return Err(format!(
            "unsupported schema_version {version}, expected {SCHEMA_VERSION}"));
    }
    let op = opt_str(o, "op", "guard_check")?;
    if !matches!(op.as_str(),
        "guard_check" | "guard_failure" | "guard_success"
        | "session_check" | "session_ttl")
    {
        return Err(format!("unsupported op '{op}'"));
    }
    let scope = opt_str(o, "scope", "login")?;
    if !matches!(scope.as_str(), "login" | "reauth") {
        return Err(format!("unsupported scope '{scope}'"));
    }
    let ip = match o.get("ip") {
        None | Some(Json::Null) => None,
        Some(v) => Some(v.as_str()
            .ok_or_else(|| "field 'ip' must be a string or null".to_string())?
            .to_string()),
    };
    let threshold = opt_int(o, "threshold", 5)?;
    if threshold < 1 {
        return Err("field 'threshold' must be >= 1".into());
    }
    Ok(Input {
        now: nonneg(req_num(o, "now")?, "now")?,
        op,
        scope,
        username: opt_str(o, "username", "")?,
        ip,
        user_state: opt_state(o, "user_state")?,
        ip_state: opt_state(o, "ip_state")?,
        threshold,
        base_minutes: nonneg(opt_num(o, "base_minutes", 1.0)?, "base_minutes")?,
        max_minutes: nonneg(opt_num(o, "max_minutes", 30.0)?, "max_minutes")?,
        token_present: opt_bool(o, "token_present", false)?,
        session_exists: opt_bool(o, "session_exists", false)?,
        session_username: opt_str(o, "session_username", "")?,
        session_expires: nonneg(opt_num(o, "session_expires", 0.0)?, "session_expires")?,
        session_password_version: opt_int(o, "session_password_version", 0)?,
        current_password_version: opt_int(o, "current_password_version", 0)?,
        remember_me: opt_bool(o, "remember_me", false)?,
        session_expire_hours: nonneg(
            opt_num(o, "session_expire_hours", 12.0)?, "session_expire_hours")?,
        remember_me_days: nonneg(
            opt_num(o, "remember_me_days", 30.0)?, "remember_me_days")?,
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
