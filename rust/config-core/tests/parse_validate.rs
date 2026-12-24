use config_core::{parse, run, validate, BarkValue};

fn codes(text: &str) -> Vec<&'static str> {
    validate(&parse(text)).iter().map(|i| i.code).collect()
}

#[test]
fn example_profile_valid() {
    let text = "oci=begin\n[DEFAULT]\nuser=ocid1.user.oc1..aaaa\n\
        fingerprint=aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99\n\
        tenancy=ocid1.tenancy.oc1..bbbb\nregion=ap-singapore-1\n\
        key_file=/root/.oci/oci_api_key.pem\noci=end\n";
    assert!(codes(text).is_empty(), "{:?}", codes(text));
}

#[test]
fn missing_and_unknown_oci() {
    let c = codes("oci=begin\n[A]\nuser=u\nbogus=1\noci=end\n");
    assert!(c.contains(&"oci.missing_required"));
    assert!(c.contains(&"oci.unknown_key"));
}

#[test]
fn placeholder_and_formats_warn_not_error() {
    let text = "oci=begin\n[A]\nuser=ocid1.user.oc1..xxxx\nfingerprint=zz\n\
        tenancy=ocid1.tenancy.oc1..xxxx\nregion=Singapore\nkey_file=/k.txt\noci=end\n";
    let issues = validate(&parse(text));
    assert!(issues.iter().all(|i| i.severity == "warning"));
    let c: Vec<_> = issues.iter().map(|i| i.code).collect();
    assert!(c.contains(&"oci.placeholder_value"));
    assert!(c.contains(&"oci.fingerprint_format"));
    assert!(c.contains(&"oci.region_format"));
    assert!(c.contains(&"oci.key_file_format"));
}

#[test]
fn bark_enabled_requires_url_key() {
    assert!(codes("bark=begin\nenabled=true\nbark=end\n")
        .contains(&"bark.missing_required"));
    assert!(!codes("bark=begin\nenabled=false\nbark=end\n")
        .contains(&"bark.missing_required"));
}

#[test]
fn bark_types() {
    let cfg = parse("bark=begin\nenabled=on\nchat_id=-42\nbark=end\n");
    assert_eq!(cfg.bark["enabled"], BarkValue::Bool(true));
    assert_eq!(cfg.bark["chat_id"], BarkValue::Int(-42));
}

#[test]
fn run_schema() {
    let out = run(r#"{"schema_version":1,"config_text":"cf_email=a@b.c\n"}"#).unwrap();
    assert!(out.contains("\"ok\":true"));
    assert!(run(r#"{"schema_version":2,"config_text":""}"#).is_err());
    assert!(run("nope").is_err());
}

#[test]
fn issues_never_echo_values() {
    let text = "oci=begin\n[A]\nuser=SECRETVALUE123\nbogus=SECRETVALUE123\noci=end\n";
    for i in validate(&parse(text)) {
        assert!(!i.message.contains("SECRETVALUE123"));
        assert!(!i.path.contains("SECRETVALUE123"));
    }
}
