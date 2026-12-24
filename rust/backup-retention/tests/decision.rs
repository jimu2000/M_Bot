use backup_retention::run;
fn backups(n: usize) -> String {
    (0..n).map(|i| format!(r#"{{"id":"b{i}","display-name":"bk{i}","lifecycle-state":"AVAILABLE","time-created":"2026-01-{:02}T00:00:00Z","type":"FULL"}}"#, i + 1))
        .collect::<Vec<_>>().join(",")
}
#[test]
fn full_full_evicts_oldest() {
    let out = run(&format!(r#"{{"schema_version":1,"backup_type":"FULL","backups":[{}]}}"#, backups(5))).unwrap();
    assert!(out.contains("delete_oldest_then_create_with_retry") && out.contains("\"id\":\"b0\""));
}
#[test]
fn full_incremental_refused() {
    let out = run(&format!(r#"{{"schema_version":1,"backup_type":"INCREMENTAL","backups":[{}]}}"#, backups(5))).unwrap();
    assert!(out.contains("refuse_incremental_full") && out.contains("\"delete_candidate\":null"));
}
#[test]
fn paid_never_full() {
    let out = run(&format!(r#"{{"schema_version":1,"paid":true,"backup_type":"FULL","backups":[{}]}}"#, backups(9))).unwrap();
    assert!(out.contains("\"limit\":null") && out.contains("\"full\":false"));
}
#[test]
fn bad_type_errors() {
    assert!(run(r#"{"schema_version":1,"backup_type":"X","backups":[]}"#).is_err());
}
#[test]
fn retention_keep_latest() {
    let out = run(&format!(r#"{{"schema_version":1,"backup_type":"FULL","retention":{{"keep_latest":2}},"backups":[{}]}}"#, backups(5))).unwrap();
    assert!(out.contains("beyond_keep_latest"));
}
