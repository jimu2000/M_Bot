use ssh_trust::{
    format_fingerprint, normalize_fingerprint, require_pinned_env, run, validate_public_key,
};

#[test]
fn normalize_and_format() {
    assert_eq!(normalize_fingerprint("AA:BB cc"), "aabbcc");
    assert_eq!(format_fingerprint("AABBCC"), "aa:bb:cc");
    assert_eq!(format_fingerprint("abcde"), "ab:cd:e");
    assert_eq!(format_fingerprint(""), "");
}

#[test]
fn env_gate() {
    for v in ["1", " true ", "YES", "on"] {
        assert!(require_pinned_env(Some(v)));
    }
    for v in ["0", "", "enable", "2"] {
        assert!(!require_pinned_env(Some(v)));
    }
    assert!(!require_pinned_env(None));
}

#[test]
fn first_pin_then_changed_rejects() {
    let out = run(r#"{"schema_version":1,"op":"pin_check","host":"203.0.113.7","port":22,"presented_fingerprint":"AA:BB"}"#).unwrap();
    assert!(out.contains(r#""reason_code":"first_pin""#), "{out}");
    assert!(out.contains(r#""next_pinned":"aabb""#), "{out}");
    let out = run(r#"{"schema_version":1,"op":"pin_check","host":"203.0.113.7","port":22,"presented_fingerprint":"ccdd","pinned_fingerprint":"aabb"}"#).unwrap();
    assert!(out.contains(r#""decision":"reject""#), "{out}");
    assert!(out.contains(r#""reason_code":"pinned_changed""#), "{out}");
}

#[test]
fn require_pinned_blocks_without_expected() {
    let out = run(r#"{"schema_version":1,"op":"pin_check","host":"h","presented_fingerprint":"aabb","require_pinned":true}"#).unwrap();
    assert!(out.contains("require_pinned_missing"), "{out}");
}

#[test]
fn drop_only_exact_port() {
    let out = run(r#"{"schema_version":1,"op":"drop_pin","host":"203.0.113.7","port":22,"entries":[{"host":"203.0.113.7","port":22,"fingerprint":"aa"},{"host":"203.0.113.7","port":16789,"fingerprint":"bb"}]}"#).unwrap();
    assert!(out.contains(r#""dropped":true"#), "{out}");
    assert!(out.contains("16789"), "{out}");
}

#[test]
fn public_key_validation() {
    let key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl user@host";
    assert_eq!(
        validate_public_key(key),
        (true, "ok", Some("ssh-ed25519".into()))
    );
    assert!(!validate_public_key("ssh-dss AAAABBBBCCCCDDDD").0);
    assert!(!validate_public_key("ssh-ed25519 AAAABBBB").0);
    assert!(!validate_public_key("").0);
}

#[test]
fn schema_errors() {
    assert!(run("{oops").is_err());
    assert!(run(r#"{"schema_version":2}"#).is_err());
    assert!(run(r#"{"schema_version":1,"op":"explode"}"#).is_err());
    assert!(run(r#"{"schema_version":1,"op":"pin_check","port":0}"#).is_err());
}
