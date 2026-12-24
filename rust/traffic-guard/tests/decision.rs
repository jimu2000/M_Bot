use traffic_guard::{decide, run, safe_rate_limit, Action, Input, Stage, VnstatAlert};

fn base() -> Input {
    Input {
        monthly_tx_bytes: 0.0,
        monthly_limit_gb: 200.0,
        over_limit_mode: 0,
        rate_limit: "1600kbit".into(),
        vnstat_ok: true,
        vnstat_no_data_streak: 0,
        vnstat_no_data_escalate_after: 6,
        chain_ok: true,
        circuit_broken: false,
        circuit_broken_v6: false,
        rate_limited: false,
        current_month: "2026-12".into(),
        last_month: Some("2026-12".into()),
        notified_stages: vec![],
        stages: vec![
            Stage { limit_gb: 100.0, title: "100".into(), sound: "minuet".into() },
            Stage { limit_gb: 50.0, title: "50".into(), sound: "telegraph".into() },
            Stage { limit_gb: 20.0, title: "20".into(), sound: "chime".into() },
            Stage { limit_gb: 5.0, title: "5".into(), sound: "glass".into() },
        ],
    }
}

const GIB: f64 = 1_073_741_824.0;

#[test]
fn trips_at_exact_limit() {
    let mut i = base();
    i.monthly_tx_bytes = 200.0 * GIB;
    let d = decide(&i);
    assert!(d.over_limit);
    assert_eq!(d.action, Action::TripCircuitBreaker);
}

#[test]
fn vnstat_down_never_trips() {
    let mut i = base();
    i.monthly_tx_bytes = 250.0 * GIB;
    i.vnstat_ok = false;
    let d = decide(&i);
    assert!(!d.over_limit);
    assert_eq!(d.action, Action::None);
    assert_eq!(d.vnstat_alert, VnstatAlert::First);
    assert!(d.skip_over_limit);
}

#[test]
fn stage_first_match_only() {
    let mut i = base();
    i.monthly_tx_bytes = 60.0 * GIB;
    let d = decide(&i);
    assert_eq!(d.stage_alert.unwrap().limit_gb, 50.0);
    assert_eq!(d.state_notified_stages, vec![50.0]);
}

#[test]
fn month_rollover_resets() {
    let mut i = base();
    i.monthly_tx_bytes = 60.0 * GIB;
    i.last_month = Some("2026-11".into());
    i.notified_stages = vec![50.0];
    let d = decide(&i);
    assert_eq!(d.stage_alert.unwrap().limit_gb, 50.0);
}

#[test]
fn safe_rate() {
    assert_eq!(safe_rate_limit("800kbit"), "800kbit");
    assert_eq!(safe_rate_limit("5mbit"), "5mbit");
    assert_eq!(safe_rate_limit("1gbit"), "1gbit");
    assert_eq!(safe_rate_limit("1600kbit;id"), "1600kbit");
    assert_eq!(safe_rate_limit(""), "1600kbit");
    assert_eq!(safe_rate_limit("kbit"), "1600kbit");
}

#[test]
fn wire_roundtrip_and_errors() {
    let out = run(r#"{"schema_version":1,"monthly_tx_bytes":214748364800,"current_month":"2026-12","last_month":"2026-12"}"#)
        .unwrap();
    assert!(out.contains("\"action\":\"trip_circuit_breaker\""), "{out}");
    assert!(run("{oops").is_err());
    assert!(run(r#"{"schema_version":2,"monthly_tx_bytes":0,"current_month":"2026-12"}"#).is_err());
    assert!(run(r#"{"schema_version":1,"monthly_tx_bytes":-5,"current_month":"2026-12"}"#).is_err());
}
