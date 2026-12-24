use mbot_pure::{dd, logparse, version};
use std::cmp::Ordering;

const PWD: &str = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";

#[test]
fn dd_script_byte_identical_to_python() {
    let cases = [
        (false, None, Some("16789"), include_str!("fixtures/dd_case0.sh")),
        (true, None, Some("2222"), include_str!("fixtures/dd_case1.sh")),
        (false, Some("us-sanjose-1"), Some("16789"), include_str!("fixtures/dd_case2.sh")),
        (true, Some("US-SANJOSE-1 "), Some("2200"), include_str!("fixtures/dd_case3.sh")),
    ];
    for (ipv6, region, port, expected) in cases {
        let got = dd::build_dd_script(PWD, port, ipv6, region).unwrap();
        assert_eq!(got, expected, "ipv6={ipv6} region={region:?}");
    }
}

#[test]
fn dd_ports_match_python() {
    assert_eq!(dd::ssh_ports_to_try(None), vec![16789, 22]);
    assert_eq!(dd::ssh_ports_to_try(Some("")), vec![16789, 22]);
    assert_eq!(dd::ssh_ports_to_try(Some("22")), vec![22, 16789]);
    assert_eq!(dd::ssh_ports_to_try(Some("16789")), vec![16789, 22]);
    assert_eq!(dd::ssh_ports_to_try(Some("2200")), vec![2200, 16789, 22]);
    assert_eq!(dd::ssh_ports_to_try(Some("bad")), vec![16789, 22]);
    assert_eq!(dd::ssh_ports_to_try(Some("0")), vec![16789, 22]);
    assert_eq!(dd::normalize_ssh_port(None).unwrap(), 16789);
    assert_eq!(dd::normalize_ssh_port(Some("  ")).unwrap(), 16789);
    assert!(dd::validate_ssh_port("65536").is_err());
    assert!(dd::validate_ssh_port("0").is_err());
    assert_eq!(dd::validate_ssh_port(" 22 ").unwrap(), 22);
}

#[test]
fn dd_password_and_mirror_match_python() {
    assert!(dd::validate_dd_password(PWD).is_ok());
    for bad in ["", "a b", "a;b", "a'b", "a:b", "a$b", "a\tb"] {
        assert!(dd::validate_dd_password(bad).is_err(), "{bad:?}");
    }
    assert_eq!(dd::dd_debian_codename().unwrap(), "trixie");
    assert_eq!(dd::dd_installnet_mirror(Some(" US-SanJose-1 ")),
               Some("http://mirrors.ocf.berkeley.edu/debian"));
    assert_eq!(dd::dd_installnet_mirror(Some("ap-singapore-1")), None);
    assert_eq!(dd::dd_netboot_sums_base(Some("us-sanjose-1")),
               "https://mirrors.ocf.berkeley.edu/debian");
    assert_eq!(dd::dd_netboot_sums_base(None), "https://deb.debian.org/debian");
}

#[test]
fn preseed_rewrite_matches_python_fixtures() {
    let data = include_str!("fixtures/preseed_cases.txt");
    for chunk in data.split("===IN===\n").skip(1) {
        let (input, rest) = chunk.split_once("===STATUS===\n").unwrap();
        let (status, rest) = rest.split_once('\n').unwrap();
        let expected_out = rest
            .strip_prefix("===OUT===\n").unwrap()
            .strip_suffix("===END===\n").unwrap();
        let (out, st) = dd::rewrite_preseed_ipv6_auto(input);
        assert_eq!(st.as_str(), status, "input={input:?}");
        assert_eq!(out, expected_out, "input={input:?}");
    }
}

#[test]
fn version_check() {
    assert_eq!(version::compare_versions("3.8", "3.8.0"), Some(Ordering::Equal));
    assert_eq!(version::compare_versions("v2.43.33", "2.43.9"), Some(Ordering::Greater));
    assert_eq!(version::compare_versions("2.43.9", "2.43.33"), Some(Ordering::Less));
    assert_eq!(version::compare_versions("", "1.0"), None);
    assert_eq!(version::compare_versions("1.x", "1.0"), None);
    assert_eq!(version::check_update("3.8", "3.9"), version::UpdateStatus::UpdateAvailable);
    assert_eq!(version::check_update("3.8", "3.8"), version::UpdateStatus::UpToDate);
    assert_eq!(version::check_update("3.8", ""), version::UpdateStatus::Unknown);
    assert_eq!(version::head_update_available("abc", "def"), version::UpdateStatus::UpdateAvailable);
    assert_eq!(version::head_update_available("abc", ""), version::UpdateStatus::Unknown);
    assert_eq!(version::head_update_available("abc", "abc"), version::UpdateStatus::UpToDate);
    assert_eq!(version::panel_version(Some(" 3.8\n")), "3.8");
    assert_eq!(version::panel_version(Some("  ")), "未知");
    assert_eq!(version::panel_version(None), "未知");
    assert_eq!(version::app_version(None), "");
    assert_eq!(version::app_version(Some("3.8\n")), "3.8");
}

#[test]
fn log_parse_and_aggregate() {
    let text = "2026-12-24 10:00:00,123 INFO tgbot.bot: started\n\
                2026-12-24 10:01:00,000 WARNING tgbot.watchdog: slow probe\n\
                2026-12-24 10:02:00,000 ERROR tgbot.bot: boom: detail\n\
                Traceback (most recent call last):\n  File \"x\", line 1\n";
    let s = logparse::summarize_log(text);
    assert_eq!(s.total_lines, 5);
    assert_eq!(s.parsed_entries, 3);
    assert_eq!(s.by_level["INFO"], 1);
    assert_eq!(s.by_level["ERROR"], 1);
    assert_eq!(s.by_logger["tgbot.bot"], 2);
    assert_eq!(s.error_messages, vec!["boom: detail".to_string()]);
    assert_eq!(s.first_timestamp.as_deref(), Some("2026-12-24 10:00:00,123"));
    assert_eq!(logparse::log_tail("a\nb\nc\n", 2), "b\nc\n");
    assert_eq!(logparse::log_tail("a\nb\n", 30), "a\nb\n");
    let (last, ok) = logparse::dd_progress("[t] downloading\n[t] InstallNET.sh SHA256 ok\n\n");
    assert!(ok && last.contains("SHA256 ok"));
    let (_, ok2) = logparse::dd_progress("[t] downloading\n");
    assert!(!ok2);
    assert_eq!(logparse::dd_failed_marker("DD_FAILED: bad hash\n").as_deref(),
               Some("DD_FAILED: bad hash"));
    assert_eq!(logparse::dd_failed_marker("random output"), None);
}
