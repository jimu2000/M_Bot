use notification_decision::{run, strip_duplicate_title};

fn out(input: &str) -> String {
    run(input).expect("valid input")
}

#[test]
fn both_channels_send() {
    let s = out(r#"{"schema_version":1,"now":1766620800,"title":"T","body":"B","telegram_token_present":true,"telegram_chat_id":1,"allowed_chat_ids":[1],"bark_enabled":true,"bark_url_present":true,"bark_key_len":32}"#);
    assert!(s.contains(r#""decision":"send""#), "{s}");
    assert!(s.contains(r#""consumed":true"#), "{s}");
}

#[test]
fn empty_whitelist_denies_telegram() {
    let s = out(r#"{"schema_version":1,"now":1766620800,"telegram_token_present":true,"telegram_chat_id":1,"allowed_chat_ids":[]}"#);
    assert!(s.contains("chat_not_whitelisted"), "{s}");
    assert!(s.contains("no_eligible_channel"), "{s}");
}

#[test]
fn duplicate_suppressed() {
    let s = out(r#"{"schema_version":1,"now":100,"event_key":"k","last_dedup_key":"k","last_dedup_ts":97,"bark_enabled":true,"bark_url_present":true,"bark_key_len":32}"#);
    assert!(s.contains(r#""reason_code":"duplicate""#), "{s}");
}

#[test]
fn hourly_limit_suppressed() {
    let s = out(r#"{"schema_version":1,"now":1766620800,"hour_window":490728,"hour_count":10,"bark_enabled":true,"bark_url_present":true,"bark_key_len":32}"#);
    assert!(s.contains("hourly_limit"), "{s}");
}

#[test]
fn strip_title() {
    assert_eq!(strip_duplicate_title("T", "T\nrest"), "rest");
    assert_eq!(strip_duplicate_title("T", "T"), "T");
    assert_eq!(strip_duplicate_title("", "x"), "x");
}

#[test]
fn bad_schema_errors() {
    assert!(run(r#"{"schema_version":2,"now":1}"#).is_err());
    assert!(run("{oops").is_err());
}
