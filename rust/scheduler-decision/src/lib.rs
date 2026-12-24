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
