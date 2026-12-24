use tgroute::*;
#[test]
fn fixture_routes_and_menu() {
    let fx = include_str!("fixtures/tgroute.tsv");
    let mut n = 0;
    for line in fx.lines() {
        let f: Vec<&str> = line.split('\t').collect();
        match f[0] {
            "route" => assert_eq!(
                route_callback(f[1]).unwrap_or("-"),
                f[2],
                "route {:?}",
                f[1]
            ),
            "menu" => assert_eq!(
                menu_key(f[1].parse().unwrap()).unwrap_or("-"),
                f[2],
                "menu {}",
                f[1]
            ),
            _ => panic!("bad fixture {line}"),
        }
        n += 1;
    }
    assert!(n >= 30, "only {n} cases");
}
#[test]
fn parse_and_pagination() {
    assert_eq!(parse_callback(None), vec![""]);
    assert_eq!(parse_callback(Some("i:detail:3")), vec!["i", "detail", "3"]);
    assert_eq!(callback_tail_index("v:volsize:0:100"), Some(100));
    assert_eq!(callback_tail_index("i:detail:-1"), Some(-1));
    assert_eq!(callback_tail_index("o:menu"), None);
    assert!(callback_data_valid("o:menu"));
    assert!(!callback_data_valid(""));
    assert!(!callback_data_valid(&"x".repeat(65)));
    assert_eq!(menu_number("inbox"), Some(53));
    assert_eq!(menu_callback(53).as_deref(), Some("o:inbox"));
    assert_eq!(menu_page_count(), 3);
    assert_eq!(menu_page(0).len(), 22);
    assert_eq!(menu_page(2).len(), 10);
    assert!(menu_page(3).is_empty());
}
