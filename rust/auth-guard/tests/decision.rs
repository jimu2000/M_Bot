use auth_guard::{guard_keys, run};

fn out(input: &str) -> String {
    run(input).expect("valid input")
}

#[test]
fn fifth_failure_locks_one_minute() {
    let s = out(r#"{"schema_version":1,"now":1000,"op":"guard_failure",
        "username":"admin","ip":null,
        "user_state":{"failures":4,"locked_until":0,"lock_level":0}}"#);
    assert!(s.contains(r#""reason_code":"locked_now""#), "{s}");
    assert!(s.contains(r#""locked_until":1060"#), "{s}");
    assert!(s.contains(r#""lock_level":1"#), "{s}");
}

#[test]
fn locked_dim_not_counted() {
    let s = out(r#"{"schema_version":1,"now":1000,"op":"guard_failure",
        "username":"admin","ip":null,
        "user_state":{"failures":0,"locked_until":1060,"lock_level":1}}"#);
    assert!(s.contains("already_locked_not_counted"), "{s}");
    assert!(s.contains(r#""locked_until":1060"#), "{s}");
}

#[test]
fn remaining_truncates_like_python_int() {
    let s = out(r#"{"schema_version":1,"now":1000,"op":"guard_check",
        "username":"admin","ip":null,
        "user_state":{"failures":0,"locked_until":1000.5,"lock_level":1}}"#);
    assert!(s.contains(r#""locked":false"#), "{s}");
    assert!(s.contains(r#""remaining_seconds":0"#), "{s}");
}

#[test]
fn login_success_keeps_ip_reauth_clears_both() {
    let login = out(r#"{"schema_version":1,"now":1000,"op":"guard_success",
        "username":"admin","ip":"203.0.113.7",
        "user_state":{"failures":3,"locked_until":0,"lock_level":0},
        "ip_state":{"failures":4,"locked_until":0,"lock_level":0}}"#);
    assert!(login.contains(r#""user_state":null"#), "{login}");
    assert!(login.contains(r#""failures":4"#), "{login}");
    let reauth = out(r#"{"schema_version":1,"now":1000,"op":"guard_success",
        "scope":"reauth","username":"admin","ip":"203.0.113.7",
        "user_state":{"failures":3,"locked_until":0,"lock_level":0},
        "ip_state":{"failures":4,"locked_until":0,"lock_level":0}}"#);
    assert!(reauth.contains(r#""ip_state":null"#), "{reauth}");
}

#[test]
fn keys_match_python_namespaces() {
    assert_eq!(guard_keys("login", "admin", Some("1.2.3.4")),
               vec!["admin", "__ip__:1.2.3.4"]);
    assert_eq!(guard_keys("reauth", "admin", Some("1.2.3.4")),
               vec!["__reauth__:admin", "__reauth__:ip:1.2.3.4"]);
    assert_eq!(guard_keys("login", "", None), vec![""]);
}

#[test]
fn session_expiry_and_version_delete() {
    let expired = out(r#"{"schema_version":1,"now":1000,"op":"session_check",
        "token_present":true,"session_exists":true,"session_username":"a",
        "session_expires":1000,"session_password_version":1,
        "current_password_version":1}"#);
    assert!(expired.contains(r#""reason_code":"expired""#), "{expired}");
    assert!(expired.contains(r#""delete_session":true"#), "{expired}");
    let valid = out(r#"{"schema_version":1,"now":1000,"op":"session_check",
        "token_present":true,"session_exists":true,"session_username":"a",
        "session_expires":2000,"session_password_version":1,
        "current_password_version":1}"#);
    assert!(valid.contains(r#""valid":true"#), "{valid}");
}

#[test]
fn ttl_defaults() {
    let s = out(r#"{"schema_version":1,"now":1000,"op":"session_ttl"}"#);
    assert!(s.contains(r#""ttl_seconds":43200"#), "{s}");
    let r = out(r#"{"schema_version":1,"now":1000,"op":"session_ttl",
        "remember_me":true}"#);
    assert!(r.contains(r#""ttl_seconds":2592000"#), "{r}");
}

#[test]
fn schema_errors_are_hard_errors() {
    assert!(run("{}").is_err());
    assert!(run(r#"{"schema_version":1,"now":1,"op":"nope"}"#).is_err());
    assert!(run("not json").is_err());
}
