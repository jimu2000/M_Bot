use i18n::*;
fn unesc(s: &str) -> Option<String> {
    if s == "-" { return None; }
    let mut out = String::new(); let mut chars = s.chars();
    while let Some(c) = chars.next() {
        if c == '\\' {
            match chars.next() { Some('n') => out.push('\n'), Some('t') => out.push('\t'),
                Some('\\') => out.push('\\'), Some(o) => { out.push('\\'); out.push(o); } None => out.push('\\') }
        } else { out.push(c); }
    }
    Some(out)
}
// minimal JSON object parse for fixture kwargs: {"k": "s"|123|1.5}
fn parse_args(json: &str) -> Vec<(String, Arg<'static>)> {
    let inner = json.trim().trim_start_matches('{').trim_end_matches('}').trim();
    if inner.is_empty() { return vec![]; }
    inner.split(", ").map(|pair| {
        let (k, v) = pair.split_once(": ").unwrap();
        let k = k.trim_matches('"').to_string();
        let arg = if let Some(s) = v.strip_prefix('"').and_then(|x| x.strip_suffix('"')) {
            Arg::Text(Box::leak(s.to_string().into_boxed_str()))
        } else if let Ok(i) = v.parse::<i64>() { Arg::Int(i) }
        else { Arg::Float(v.parse().unwrap()) };
        (k, arg)
    }).collect()
}
fn refs<'a>(args: &'a [(String, Arg<'static>)]) -> Vec<(&'a str, Arg<'static>)> {
    args.iter().map(|(k, v)| (k.as_str(), *v)).collect()
}
#[test]
fn i18n_differential_fixture() {
    let fx = include_str!("fixtures/i18n.tsv");
    let mut n = 0;
    for line in fx.lines() {
        let f: Vec<&str> = line.split('\t').collect();
        match f[0] {
            "norm" => assert_eq!(normalize_lang(unesc(f[1]).as_deref()),
                unesc(f[2]).as_deref(), "norm {:?}", f[1]),
            "t" => { let a = parse_args(&unesc(f[3]).unwrap());
                assert_eq!(t(unesc(f[1]).as_deref(), &unesc(f[2]).unwrap(), &refs(&a)),
                    unesc(f[4]).unwrap(), "t {:?} {:?}", f[1], f[2]); }
            "menu" => assert_eq!(menu_item_label(&unesc(f[1]).unwrap(), unesc(f[2]).as_deref()),
                unesc(f[3]).unwrap(), "menu {:?}", f[1]),
            "fmt" => { let a = parse_args(&unesc(f[2]).unwrap());
                let text = unesc(f[1]).unwrap();
                assert_eq!(format_text(&text, &refs(&a)).unwrap_or(text.clone()),
                    unesc(f[3]).unwrap(), "fmt {:?}", f[1]); }
            other => panic!("bad fixture {other}"),
        }
        n += 1;
    }
    assert!(n >= 30, "only {n} cases");
}
#[test]
fn i18n_extra_rules() {
    assert_eq!(STRINGS.len(), 533);
    // fallback: en missing -> zh; both missing -> None
    let table = [("a", Some("中"), None), ("b", None, Some("EN")), ("c", None, None)];
    assert_eq!(lookup(&table, Some("en"), "a"), Some("中"));
    assert_eq!(lookup(&table, Some("zh"), "b"), None);
    assert_eq!(lookup(&table, Some("en"), "c"), None);
    assert_eq!(lookup(&table, None, "zz"), None);
    assert_eq!(t(Some("en"), "common.cancel", &[]), "Cancelled.");
    assert_eq!(format_text("{v}", &[("v", Arg::Float(f64::INFINITY))]).unwrap(), "inf");
    assert_eq!(format_text("{v:d}", &[("v", Arg::Int(3))]), None); // unsupported spec: fail-closed
}
