//! Pure scheduler decision. No I/O, execution, or deploy; caller enforces.
#[derive(Debug, PartialEq, Eq)]
pub struct Decision {
    pub action: &'static str,
    pub reason: &'static str,
    pub next_due: i64,
    pub overdue: i64,
}
fn d(a: &'static str, r: &'static str, n: i64, o: i64) -> Decision {
    Decision {
        action: a,
        reason: r,
        next_due: n,
        overdue: o,
    }
}
#[allow(clippy::too_many_arguments)]
pub fn decide(
    enabled: i64,
    now: i64,
    last: i64,
    interval: i64,
    tz_off: i64,
    wstart: i64,
    wend: i64,
    grace: i64,
    min_gap: i64,
    runs_today: i64,
    max_runs: i64,
) -> Decision {
    if !(enabled == 0 || enabled == 1)
        || now <= 0
        || last < 0
        || interval <= 0
        || !(-720..=840).contains(&tz_off)
        || !(0..1440).contains(&wstart)
        || !(1..=1440).contains(&wend)
        || wstart >= wend
        || grace < 0
        || min_gap < 0
        || runs_today < 0
        || max_runs < 0
        || last > now.saturating_add(300)
    {
        return d("skip", "invalid_input", 0, 0);
    }
    let local = now.saturating_add(tz_off * 60);
    let day = local.div_euclid(86400);
    let minute = local.rem_euclid(86400) / 60;
    let midnight_next = (day + 1).saturating_mul(86400).saturating_sub(tz_off * 60);
    if enabled == 0 {
        return d("skip", "disabled", 0, 0);
    }
    if max_runs > 0 && runs_today >= max_runs {
        return d("skip", "daily_cap", midnight_next, 0);
    }
    if minute < wstart || minute >= wend {
        let mut nxt = day
            .saturating_mul(86400)
            .saturating_add(wstart * 60)
            .saturating_sub(tz_off * 60);
        if nxt <= now {
            nxt = nxt.saturating_add(86400)
        }
        return d("wait", "outside_window", nxt, 0);
    }
    if last == 0 {
        return d("run", "first_run", now, 0);
    }
    let due = last.saturating_add(interval);
    let overdue = now.saturating_sub(due).max(0);
    if now < due {
        return d("wait", "not_due", due, 0);
    }
    if min_gap > 0 && now.saturating_sub(last) < min_gap {
        return d("wait", "min_gap", last.saturating_add(min_gap), overdue);
    }
    if grace > 0 && overdue > grace {
        let nxt = due.saturating_add(
            (now.saturating_sub(due).saturating_add(interval - 1) / interval)
                .saturating_mul(interval),
        );
        return d("skip", "missed_beyond_grace", nxt, overdue);
    }
    d(
        "run",
        if overdue > 0 { "catch_up" } else { "due" },
        now.saturating_add(interval),
        overdue,
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn window_and_cap() {
        assert_eq!(
            decide(
                1,
                1767225600 + 43200,
                1767225600 + 39600,
                3600,
                0,
                600,
                660,
                600,
                0,
                0,
                0
            )
            .reason,
            "outside_window"
        );
        assert_eq!(
            decide(1, 100000, 0, 3600, 480, 0, 1440, 0, 0, 3, 3).reason,
            "daily_cap"
        );
        assert_eq!(
            decide(1, 100000, 99900, 60, 480, 0, 1440, 0, 3600, 0, 0).reason,
            "min_gap"
        );
        assert_eq!(
            decide(1, 100000, 0, 0, 480, 0, 1440, 0, 0, 0, 0).reason,
            "invalid_input"
        );
        assert_eq!(
            decide(1, 100000, 96400 - 1, 3600, 480, 0, 1440, 0, 0, 0, 0).reason,
            "catch_up"
        );
    }
    #[test]
    fn basic() {
        assert_eq!(
            decide(1, 100000, 0, 3600, 480, 0, 1440, 600, 0, 0, 0).reason,
            "first_run"
        );
        assert_eq!(
            decide(0, 100000, 0, 3600, 480, 0, 1440, 600, 0, 0, 0).action,
            "skip"
        );
        assert_eq!(
            decide(1, 100000, 96400, 3600, 480, 0, 1440, 600, 0, 0, 0).reason,
            "due"
        );
        assert_eq!(
            decide(1, 100000, 90000, 3600, 480, 0, 1440, 600, 0, 0, 0).reason,
            "missed_beyond_grace"
        );
    }
}

// ---------- schema v1 wire format (stdin JSON envelope) ----------
// Request:  {"schema_version":1,"op":"<op>","input":{...}}
// Success:  {"schema_version":1,"op":"<op>","ok":true,"result":{...}}
// Error:    {"schema_version":1,"ok":false,"error":"bad_input: ..."}
// Unknown top-level/input keys and wrong types are rejected (fail-closed);
// decision variants (action/command/url/calls/logs/...) never pass through
// because result keys are built here from an allowlist only.
pub mod json;
use json::Json;
use std::collections::BTreeMap;

pub fn error_json(message: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("ok".into(), Json::Bool(false));
    m.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(m)
}
fn ok_json(op: &str, result: Json) -> String {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("op".into(), Json::Str(op.to_string()));
    m.insert("ok".into(), Json::Bool(true));
    m.insert("result".into(), result);
    json::to_string(&Json::Obj(m))
}
fn obj(pairs: Vec<(&str, Json)>) -> Json {
    Json::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}
fn envelope<'a>(root: &'a Json, ops: &[&str]) -> Result<(&'a str, &'a Json), String> {
    let Json::Obj(map) = root else { return Err("bad_input: root must be object".into()) };
    for k in map.keys() {
        if !matches!(k.as_str(), "schema_version" | "op" | "input") {
            return Err(format!("bad_input: unknown field '{k}'"));
        }
    }
    match root.get("schema_version") {
        Some(Json::Num(n)) if *n == 1.0 => {}
        _ => return Err("bad_input: schema_version must be 1".into()),
    }
    let op = root.get("op").and_then(Json::as_str)
        .ok_or("bad_input: op must be a string")?;
    if !ops.contains(&op) {
        return Err(format!("bad_input: unknown op '{op}'"));
    }
    let input = root.get("input").ok_or("bad_input: missing input")?;
    if !matches!(input, Json::Obj(_)) {
        return Err("bad_input: input must be object".into());
    }
    Ok((op, input))
}
fn check_keys(input: &Json, allowed: &[&str]) -> Result<(), String> {
    if let Json::Obj(map) = input {
        for k in map.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(format!("bad_input: unknown input field '{k}'"));
            }
        }
    }
    Ok(())
}
#[allow(dead_code)]
fn req_str<'a>(o: &'a Json, k: &str) -> Result<&'a str, String> {
    o.get(k).and_then(Json::as_str)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a string"))
}
#[allow(dead_code)]
fn req_bool(o: &Json, k: &str) -> Result<bool, String> {
    o.get(k).and_then(Json::as_bool)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a boolean"))
}
#[allow(dead_code)]
fn req_int(o: &Json, k: &str) -> Result<i64, String> {
    match o.get(k) {
        Some(Json::Num(n)) if n.is_finite() && n.fract() == 0.0
            && *n >= i64::MIN as f64 && *n <= i64::MAX as f64 => Ok(*n as i64),
        _ => Err(format!("bad_input: field '{k}' must be an integer")),
    }
}

pub fn run(input_text: &str) -> Result<String, String> {
    let root = json::parse(input_text).map_err(|e| format!("bad_input: {e}"))?;
    let (op, input) = envelope(&root, &["decide"])?;
    let keys = ["enabled","now","last","interval","tz_off","wstart","wend",
                "grace","min_gap","runs_today","max_runs"];
    check_keys(input, &keys)?;
    let mut v = [0i64; 11];
    for (i, k) in keys.iter().enumerate() { v[i] = req_int(input, k)?; }
    let d = decide(v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10]);
    Ok(ok_json(op, obj(vec![
        ("ok", Json::Bool(true)),
        ("action", Json::Str(d.action.into())),
        ("reason", Json::Str(d.reason.into())),
        ("next_due", Json::Num(d.next_due as f64)),
        ("overdue", Json::Num(d.overdue as f64)),
    ])))
}
