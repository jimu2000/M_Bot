use mbot_pure::instance::*;
use std::collections::HashSet;

fn opt(s: &str) -> Option<&str> {
    if s == "-" { None } else { Some(s) }
}
fn opti(s: &str) -> Option<i64> {
    opt(s).map(|v| v.parse().unwrap())
}
fn show<T: ToString>(v: Option<T>) -> String {
    v.map(|x| x.to_string()).unwrap_or_else(|| "-".into())
}

#[test]
fn instance_differential_fixture() {
    let text = include_str!("fixtures/instance_cases.txt");
    let mut n = 0;
    for line in text.lines() {
        let p: Vec<&str> = line.split('|').collect();
        let got = match p[0] {
            "shape" => {
                let (s, note) = resolve_shape(opt(p[1]));
                format!("{}~{}", show(s), show(note))
            }
            "arch" => resolve_arch(opt(p[1])).to_string(),
            "spec" => {
                let (a, b) = resolve_spec(opt(p[1]), opti(p[2]), opti(p[3]));
                format!("{}~{}", show(a), show(b))
            }
            "name" => generate_display_name(opt(p[1]), opti(p[2]), opti(p[3]), p[4], p[5]),
            "uniq" => {
                let existing: HashSet<String> = if p[3] == "-" {
                    HashSet::new()
                } else {
                    p[3].split(',').map(|s| s.to_string()).collect()
                };
                uniquify_display_name(p[1], p[2].parse().unwrap(), &existing)
            }
            "custom" => match parse_custom(p[1], p[2]) {
                Ok(v) => v,
                Err(e) => format!("ERR:{e}"),
            },
            "cap" => show(check_a1_single_instance_cap(
                opt(p[1]).map(|v| v.parse().unwrap()),
                opt(p[2]).map(|v| v.parse().unwrap()),
            )),
            "norm" => {
                let s = normalize_shape(opt(p[1]));
                if s.is_empty() { "-".into() } else { s }
            }
            "imgarch" => show(image_arch_from_name(opt(p[1]))),
            other => panic!("unknown kind {other}"),
        };
        assert_eq!(got, p[p.len() - 1], "line: {line}");
        n += 1;
    }
    assert!(n >= 30, "only {n} cases");
}

#[test]
fn instance_extra_rules() {
    assert_eq!(validate_display_name("  ARM_2026-12-25 ").unwrap(), "ARM_2026-12-25");
    assert_eq!(validate_display_name("   ").unwrap_err(), "新实例名不能为空");
    assert!(validate_display_name(&"x".repeat(255)).is_ok());
    assert_eq!(
        validate_display_name(&"x".repeat(256)).unwrap_err(),
        "新实例名不能超过 255 字符"
    );
    assert!(shape_config_needed("VM.Standard.A1.Flex", Some(1), Some(6)));
    assert!(!shape_config_needed("VM.Standard.A1.Flex", Some(1), None));
    assert!(!shape_config_needed("VM.Standard.E2.1.Micro", Some(1), Some(1)));
    assert!(validate_resize(1, 6).is_ok());
    assert_eq!(validate_resize(0, 6).unwrap_err(), "OCPU 必须是大于 0 的整数");
    assert_eq!(validate_resize(1, 0).unwrap_err(), "内存必须是大于 0 的整数（GB）");
}
