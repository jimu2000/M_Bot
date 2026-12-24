use capacity_retry::{decide, interval_jitter, run, Input, Outcome};

fn base(outcome: Outcome) -> Input {
    Input {
        outcome,
        cancelled: false,
        attempts: 1.0,
        max_attempts: Some(1440.0),
        elapsed_seconds: 0.0,
        max_total_seconds: Some(43200.0),
        backoff_seconds: 60.0,
        quota_transient: 0,
        quota_verify_ok: false,
        min_delay: None,
        max_delay: None,
        jitter_fraction: 0.0,
        shape: "VM.Standard.E2.1.Micro".into(),
        spec_mode_batch: true,
        count: None,
        ocpus: None,
        memory_gb: None,
        boot_volume_size_gbs: None,
        e2_count: 0.0,
        a1_ocpu_used: 0.0,
        a1_memory_used_gb: 0.0,
        boot_used_gb: 0.0,
    }
}

#[test]
fn capacity_wait_default_and_jitter_bounds() {
    assert_eq!(decide(&base(Outcome::Capacity)).unwrap().wait_seconds, 25.0);
    let mut i = base(Outcome::Capacity);
    i.jitter_fraction = 1.0;
    assert_eq!(decide(&i).unwrap().wait_seconds, 30.0);
    i.jitter_fraction = -1.0;
    assert_eq!(decide(&i).unwrap().wait_seconds, 20.0);
}

#[test]
fn custom_range_and_min_gt_max_error() {
    assert_eq!(interval_jitter(Some(20.0), Some(50.0)).unwrap(), (35.0, 15.0));
    assert!(interval_jitter(Some(50.0), Some(20.0)).is_err());
    // Falsy/missing side falls back to defaults, like Python.
    assert_eq!(interval_jitter(Some(0.0), Some(50.0)).unwrap(), (25.0, 5.0));
    assert_eq!(interval_jitter(Some(100.0), None).unwrap(), (25.0, 5.0));
}

#[test]
fn backoff_doubles_to_cap_and_resets() {
    let mut i = base(Outcome::RateLimited);
    i.backoff_seconds = 480.0;
    let d = decide(&i).unwrap();
    assert_eq!(d.wait_seconds, 480.0);
    assert_eq!(d.next_backoff_seconds, 600.0);
    let d = decide(&base(Outcome::Capacity)).unwrap();
    assert_eq!(d.next_backoff_seconds, 60.0);
}

#[test]
fn quota_transient_limit() {
    let mut i = base(Outcome::QuotaExceeded);
    i.quota_verify_ok = true;
    i.quota_transient = 2;
    assert_eq!(decide(&i).unwrap().action, "retry_quota_transient");
    i.quota_transient = 3;
    assert_eq!(decide(&i).unwrap().action, "stop_quota");
    i.quota_transient = 0;
    i.quota_verify_ok = false;
    assert_eq!(decide(&i).unwrap().action, "stop_quota");
}

#[test]
fn precheck_order_cancelled_timeout_attempts() {
    let mut i = base(Outcome::Precheck);
    i.cancelled = true;
    i.attempts = 9999.0;
    i.elapsed_seconds = 999999.0;
    assert_eq!(decide(&i).unwrap().action, "stop_cancelled");
    i.cancelled = false;
    assert_eq!(decide(&i).unwrap().action, "stop_timeout");
    i.elapsed_seconds = 0.0;
    assert_eq!(decide(&i).unwrap().action, "stop_max_attempts");
    i.attempts = 0.0;
    let d = decide(&i).unwrap();
    assert_eq!(d.action, "attempt");
    assert_eq!(d.next_attempts, 1.0);
}

#[test]
fn spec_selection_and_shape_config() {
    let mut i = base(Outcome::Capacity);
    i.shape = "VM.Standard.A1.Flex".into();
    i.ocpus = Some(4.0);
    i.memory_gb = Some(24.0);
    let d = decide(&i).unwrap();
    assert!(d.spec.can_launch && d.spec.include_shape_config);
    assert_eq!(d.spec.quota_checks.len(), 3);
    i.a1_ocpu_used = 1.0;
    assert!(!decide(&i).unwrap().spec.can_launch);
    // Short shape name: spec ok, but quota-check list empty (exact-name rule).
    i.a1_ocpu_used = 0.0;
    i.shape = "A1.Flex".into();
    let d = decide(&i).unwrap();
    assert!(d.spec.can_launch);
    assert!(d.spec.quota_checks.is_empty());
}

#[test]
fn wire_roundtrip_and_errors() {
    let out = run(r#"{"schema_version":1,"outcome":"rate_limited"}"#).unwrap();
    assert!(out.contains("\"action\":\"retry_rate_limited\""));
    assert!(run(r#"{"schema_version":2,"outcome":"capacity"}"#).is_err());
    assert!(run(r#"{"schema_version":1,"outcome":"nope"}"#).is_err());
    assert!(run("{oops").is_err());
}
